# 원하는이름.damilab.cc 연결 방법

`myname.damilab.cc` 같은 주소를 쓰려면, 원하는 이름과 웹사이트 실행 위치를 `damilab.cc` 관리자에게 전달하면 된다. 관리자는 주소를 등록하고 해당 웹사이트에 연결한다. 직접 설정하려면 도메인 관리 권한과 서버 설정 권한이 필요하다.

이 문서는 2026-09-28에 확인한 연구실 서버의 Cloudflare Tunnel 설정을 기준으로 작성했다. 실제 주소를 새로 등록하거나 운영 설정을 변경하지는 않았다. 담당자 연락처와 별도 신청 페이지 유무는 확인하지 못했다.

## 1. 원하는 주소와 웹사이트 위치 정하기

`damilab.cc` 앞에 붙는 `myname` 부분을 **서브도메인**이라고 한다. 예시는 다음과 같다.

| 항목 | 예시 |
|---|---|
| 원하는 주소 | `myname.damilab.cc` |
| 용도 | 개인 홈페이지 |
| 웹사이트가 실행되는 서버 | 기존 연구실 서버 |
| 서버 안에서 접속하는 주소 | `http://127.0.0.1:9000` |

`myname`과 `9000`은 설명용 예시다. 실제 사용할 이름과 포트로 바꿔야 한다. 포트는 서버 안에서 웹사이트를 구분하는 번호다. 이름은 영문 소문자·숫자·하이픈으로 정하면 다루기 쉽다.

이미 쓰는 이름인지 관리자가 확인해야 한다. 접속이 안 되는 주소도 등록돼 있을 수 있다. `damilab.cc` 아래 이름을 추가하는 작업이므로 별도 도메인 구매는 필요하지 않다.

## 2. 관리자에게 연결 요청하기

아래 내용을 복사해서 보내면 된다.

```text
damilab.cc 서브도메인 연결 부탁드립니다.

원하는 주소: myname.damilab.cc
용도: 개인 홈페이지
실행 서버: [서버 이름 또는 접속 정보]
웹사이트 주소와 포트: http://127.0.0.1:9000
담당자: [이름 / 연락처]
```

웹사이트는 먼저 서버에서 실행돼 있어야 한다. 주소만 등록하면 홈페이지 파일이나 앱이 자동으로 생기지는 않는다.

다른 서버나 개인 PC에서 실행한다면 그 사실을 적어야 한다. 아래 설정의 `localhost`는 **터널이 실행되는 서버 자신**을 뜻한다. 다른 PC의 `localhost:9000`으로 연결되지는 않는다. 관리자가 해당 서버용 터널이나 접근 가능한 내부 주소를 정해야 한다.

## 3. 관리자: 주소를 웹사이트에 연결하기

현재 서버는 다음 구조를 사용한다.

```text
방문자 → https://myname.damilab.cc
       → Cloudflare → share-page 터널
       → 서버의 http://127.0.0.1:9000
```

Cloudflare Tunnel은 외부 요청을 서버 안의 웹사이트까지 전달하는 연결 통로다. DNS는 주소가 어느 터널로 갈지 정하고, 터널 설정은 어느 웹사이트로 갈지 정한다. 둘 다 필요하다.

현재 설정 파일은 `/home/dgu/.cloudflared/config.yml`, 터널 이름은 `share-page`다. 확인한 기존 연결 예시는 다음과 같다. 이 표는 설정값이며 각 웹사이트의 접속 상태를 검사한 결과는 아니다.

| 주소 | 기본 연결 대상 |
|---|---|
| `project.damilab.cc` | `http://localhost:8053` |
| `onchain.damilab.cc` | `http://localhost:8061` |
| `nuiniun.damilab.cc` | `http://localhost:8765` |

먼저 터널이 실행되는 서버에서 새 웹사이트가 응답하는지 확인한다.

```bash
curl -I http://127.0.0.1:9000
```

연결 오류가 나면 웹사이트 실행 상태와 포트를 먼저 확인한다.

설정 파일을 백업한 뒤, 기존 `ingress:` 목록에 아래 두 줄을 추가한다. **마지막 `- service: http_status:404` 바로 위**에 넣고 기존 항목은 유지한다.

```yaml
  - hostname: myname.damilab.cc
    service: http://127.0.0.1:9000
```

터널은 위에서부터 주소를 비교한다. 마지막 `http_status:404`는 어느 항목에도 맞지 않는 요청을 처리하므로 항상 맨 아래에 있어야 한다. [Cloudflare 설정 파일 안내](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/configuration-file/)

설정 형식과 연결 대상을 확인한다.

```bash
/home/dgu/.local/bin/cloudflared tunnel \
  --config /home/dgu/.cloudflared/config.yml ingress validate

/home/dgu/.local/bin/cloudflared tunnel \
  --config /home/dgu/.cloudflared/config.yml \
  ingress rule https://myname.damilab.cc
```

두 번째 명령에서 `myname.damilab.cc`와 `http://127.0.0.1:9000` 항목이 선택돼야 한다.

## 4. 관리자: DNS 등록하고 설정 반영하기

현재 서버에서 도메인 관리 권한이 있는 계정으로 실행한다.

```bash
/home/dgu/.local/bin/cloudflared tunnel route dns share-page myname.damilab.cc
```

이 명령은 새 주소가 `share-page` 터널을 가리키도록 DNS의 CNAME 레코드를 만든다. 기존 인증 설정이 필요하며, 권한이 없는 사용자에게 인증서나 인증 파일을 복사해 줄 필요는 없다. 관리자가 실행하면 된다.

Cloudflare 웹 화면에서도 `damilab.cc`의 **DNS → Records → Add record**에서 등록할 수 있다. Type은 `CNAME`, Name은 `myname`, Target은 해당 터널의 `<터널 UUID>.cfargotunnel.com`이다. CLI와 웹 화면 중 한 방법만 사용하면 된다. [Cloudflare DNS 등록 안내](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/dns/)

같은 이름의 DNS 레코드가 있다는 오류가 나면 기존 사용처를 확인한다. 다른 웹사이트가 쓰는 주소를 덮어쓰지 않는다.

이어서 실행 중인 터널이 수정한 설정을 읽도록 반영한다. 현재 PM2 등록 이름은 `cloudflare-tunnel`이다.

```bash
pm2 restart cloudflare-tunnel
```

**현재 서버에서는 위 명령만으로 끝내면 안 된다.** 확인 시점에 같은 `share-page` 터널이 PM2 안팎에서 각각 하나씩 실행 중이었다. 이전 설정을 읽은 프로세스가 남으면 새 주소가 간헐적으로 404를 반환할 수 있다.

관리자는 아래 명령으로 현재 프로세스를 확인하고, PM2 밖의 기존 프로세스도 종료·재실행하거나 새 설정의 프로세스로 교체해야 한다. 공유 터널의 재시작은 연결된 다른 웹사이트에도 영향을 줄 수 있다.

```bash
pgrep -af 'cloudflared tunnel.*run share-page'
```

Cloudflare는 새 설정으로 프로세스를 먼저 띄우고 연결을 확인한 뒤 이전 프로세스를 종료하는 방법을 안내한다. [설정 변경 반영 방법](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/configuration-file/#update-a-configuration-file)

## 5. 새 주소로 접속하기

브라우저에서 `https://myname.damilab.cc`를 열어 원하는 웹사이트가 나오는지 확인한다. 서버에서도 응답을 확인할 수 있다.

```bash
curl -I https://myname.damilab.cc
```

| 증상 | 확인할 곳 |
|---|---|
| 주소를 찾을 수 없음 | DNS 등록 여부와 이름 오타 |
| 404 | 터널의 hostname, 항목 순서, 이전 설정의 프로세스 잔존 여부. 앱 자체의 404인지도 확인 |
| 502 | 웹사이트 실행 상태, 연결 주소와 포트 |
| 터널 연결 오류 | `share-page` 실행 상태와 로그 |
| 터미널을 닫으면 접속 불가 | 웹사이트와 터널을 계속 실행하도록 PM2 등 실행 관리 설정 |

지금 할 일: 위 요청 양식에 원하는 이름과 실행 서버를 채워 관리자에게 전달하기.
