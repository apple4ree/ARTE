"""Landlock 안에서 테스트를 실행하기 전에 통신과 외부 프로세스 접근을 제한한다."""
import ctypes
import errno
import os
import resource
import sys


def main():
    api = ctypes.CDLL("libseccomp.so.2")
    api.seccomp_init.argtypes = [ctypes.c_uint32]
    api.seccomp_init.restype = ctypes.c_void_p
    api.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    api.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    api.seccomp_load.argtypes = [ctypes.c_void_p]
    rules = api.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not rules:
        raise RuntimeError("seccomp_init 실패")
    denied = ("socket", "socketcall", "ptrace", "process_vm_readv", "process_vm_writev",
              "pidfd_getfd", "io_uring_setup", "setsid", "setpgid", "keyctl",
              "add_key", "request_key", "unshare", "setns", "bpf")
    for name in denied:
        syscall = api.seccomp_syscall_resolve_name(name.encode())
        if syscall >= 0 and api.seccomp_rule_add(rules, 0x00050000 | errno.EPERM, syscall, 0):
            raise RuntimeError("seccomp_rule_add 실패")
    if api.seccomp_load(rules):
        raise RuntimeError("seccomp_load 실패")
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    os.nice(10)
    resource.setrlimit(resource.RLIMIT_AS, (4 * 1024**3,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (120, 125))
    resource.setrlimit(resource.RLIMIT_FSIZE, (32 * 1024**2,) * 2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # 커널의 사용자별 스레드 수에는 이 PID 네임스페이스 밖의 작업도 포함된다.
    # 자식 하나를 만들 수 있는 실제 한도에서 테스트에 필요한 여유만 더한다.
    limit = int(sys.argv[1])
    _, hard = resource.getrlimit(resource.RLIMIT_NPROC)
    for _ in range(256):
        resource.setrlimit(resource.RLIMIT_NPROC, (limit, hard))
        try:
            pid = os.fork()
        except BlockingIOError:
            limit += 16
            continue
        if pid == 0:
            os._exit(0)
        os.waitpid(pid, 0)
        resource.setrlimit(resource.RLIMIT_NPROC, (limit + 16,) * 2)
        break
    else:
        raise RuntimeError("테스트 프로세스 한도를 확보하지 못했습니다.")
    os.execv(sys.argv[2], sys.argv[2:])


if __name__ == "__main__":
    main()
