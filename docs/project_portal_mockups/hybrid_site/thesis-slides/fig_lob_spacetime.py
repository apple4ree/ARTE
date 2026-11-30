# 학위논문 데이터(NASDAQ MBP-10)로 호가창의 공간 축(가격 단계)과 시간 축(사건)을 한 그림에 그린다.
# (a) 한 시점의 호가창: 가격 단계별 잔량  (b) 5초 동안의 변화: 가격 x 시간, 색 = 잔량, 체결 표시  (c) 사건 시각: 추가·취소·체결
import sys, numpy as np, pandas as pd, pyarrow.parquet as pq
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.colors import LinearSegmentedColormap, LogNorm

for f in fm.findSystemFonts(['/home/dgu/.local/share/fonts/arte-times-new-roman']):
    fm.fontManager.addfont(f)
plt.rcParams.update({'font.family': 'Times New Roman', 'font.size': 15, 'axes.linewidth': 0.8})

SRC = '/home/dgu/tick/databento_us/split/20260817/NVDA_XNAS_20260817.parquet'
T0, SPAN, SNAP = '13:53:55', 5.0, 2.5      # 창 시작, 길이(초), 스냅숏 시점(초)
OUT = sys.argv[1]

cols = ['time', 'ts_event', 'source_action', 'current_price'] + \
       [f'{s}{i}_{k}' for i in range(1, 11) for s in ('ask', 'bid') for k in ('price', 'quantity')]
t = pq.read_table(SRC, columns=cols).to_pandas()
start = t.index[t.time >= T0][0]
ts0 = t.ts_event.iloc[start]
w = t[(t.ts_event >= ts0) & (t.ts_event < ts0 + SPAN * 1e9)].copy()
w['sec'] = (w.ts_event - ts0) / 1e9
prev = t.iloc[start - 1]                     # 창 시작 직전 상태

# 가격 격자 (센트)
pr = np.concatenate([w[[f'bid{i}_price' for i in range(1, 11)] + [f'ask{i}_price' for i in range(1, 11)]].values.ravel()])
pr = pr[np.isfinite(pr)]
lo, hi = np.round(pr.min(), 2), np.round(pr.max(), 2)
grid = np.round(np.arange(lo, hi + 0.0001, 0.01), 2)
gi = {p: k for k, p in enumerate(grid)}

def book(row):
    b = np.zeros(len(grid)); a = np.zeros(len(grid))
    for i in range(1, 11):
        for side, arr in (('bid', b), ('ask', a)):
            p, q = row[f'{side}{i}_price'], row[f'{side}{i}_quantity']
            if np.isfinite(p) and q > 0 and round(p, 2) in gi:
                arr[gi[round(p, 2)]] = q
    return b, a

# 시간 격자 10 ms
nb = int(SPAN * 100)
B = np.zeros((len(grid), nb)); A = np.zeros((len(grid), nb))
rows = w.reset_index(drop=True)
k = -1; cur = book(prev)
for j in range(nb):
    tj = j / 100
    while k + 1 < len(rows) and rows.sec[k + 1] <= tj:
        k += 1; cur = book(rows.iloc[k])
    B[:, j], A[:, j] = cur
best_bid = np.array([grid[np.nonzero(B[:, j])[0].max()] for j in range(nb)])
best_ask = np.array([grid[np.nonzero(A[:, j])[0].min()] for j in range(nb)])
js = int(SNAP * 100)

blue = LinearSegmentedColormap.from_list('b', ['#eaf1fb', '#2f5fa8'])
red = LinearSegmentedColormap.from_list('r', ['#fbecec', '#b83a3a'])
qmax = max(B.max(), A.max())
norm = LogNorm(vmin=50, vmax=qmax)

fig = plt.figure(figsize=(9.6, 5.6))
gs = fig.add_gridspec(2, 2, width_ratios=[1, 2.6], height_ratios=[4.2, 1], wspace=0.06, hspace=0.12)
ax0 = fig.add_subplot(gs[0, 0]); ax1 = fig.add_subplot(gs[0, 1], sharey=ax0); ax2 = fig.add_subplot(gs[1, 1], sharex=ax1)
fig.add_subplot(gs[1, 0]).axis('off')

# (a) 스냅숏: 가로 막대
yb = grid[B[:, js] > 0]; ya = grid[A[:, js] > 0]
ax0.barh(yb, B[B[:, js] > 0, js], height=0.008, color='#2f5fa8')
ax0.barh(ya, A[A[:, js] > 0, js], height=0.008, color='#b83a3a')
ax0.invert_xaxis()
ax0.set_xlabel('Displayed quantity (shares)')
ax0.set_ylabel('Price ($)')
ax0.set_title('(a) One instant', fontsize=15.5, loc='left')
bb, ba = best_bid[js], best_ask[js]
ax0.text(A[gi[ba], js] + 40, ba, 'best ask', ha='right', va='center', fontsize=13.5, color='#7a1f1f', zorder=5, bbox=dict(fc='white', ec='none', pad=0.5))
ax0.text(B[gi[bb], js] + 40, bb, 'best bid', ha='right', va='center', fontsize=13.5, color='#1d3d73', zorder=5, bbox=dict(fc='white', ec='none', pad=0.5))
ax0.text(0.04, 0.97, 'Ask side\n(sell orders)', transform=ax0.transAxes, va='top', fontsize=13.5, color='#b83a3a')
ax0.text(0.04, 0.03, 'Bid side\n(buy orders)', transform=ax0.transAxes, va='bottom', fontsize=13.5, color='#2f5fa8')
ax0.yaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter('%.2f'))

# (b) 시공간: 색 = 잔량
ext = [0, SPAN, grid[0] - 0.005, grid[-1] + 0.005]
Bm = np.ma.masked_where(B == 0, B); Am = np.ma.masked_where(A == 0, A)
ax1.imshow(Bm, aspect='auto', origin='lower', extent=ext, cmap=blue, norm=norm, interpolation='nearest')
ax1.imshow(Am, aspect='auto', origin='lower', extent=ext, cmap=red, norm=norm, interpolation='nearest')
x = np.arange(nb) / 100
ax1.step(x, best_ask, where='post', color='#7a1f1f', lw=2.6, label='best ask')
ax1.step(x, best_bid, where='post', color='#0f2a55', lw=2.6, label='best bid')
tr = rows[rows.source_action == 'T']
ax1.scatter(tr.sec, tr.current_price, marker='x', s=70, color='black', lw=2.0, label='trade', zorder=3)
ax1.axvline(SNAP, color='#444', ls='--', lw=0.9)
ax1.text(SNAP + 0.04, grid[-1] - 0.002, 'instant in (a)', fontsize=13.5, va='top')
ax1.set_title('(b) Over time (color = quantity)', fontsize=15.5, loc='left')
ax1.tick_params(labelleft=False, labelbottom=False)
ax1.legend(loc='lower right', fontsize=13, frameon=True, framealpha=0.9)

# (c) 사건 시각
ev = {'A': ('Add (limit order)', '#2f7d4f', 2), 'C': ('Cancel', '#9a6a14', 1), 'T': ('Trade', '#000000', 0)}
for a, (lab, c, yy) in ev.items():
    s = rows[rows.source_action == a].sec
    ax2.vlines(s, yy - 0.35, yy + 0.35, color=c, lw=0.6)
ax2.set_yticks([2, 1, 0]); ax2.set_yticklabels([ev['A'][0], ev['C'][0], ev['T'][0]], fontsize=13)
ax2.yaxis.tick_right()
ax2.set_ylim(-0.6, 2.6)
ax2.set_xlim(0, SPAN)
ax2.set_xlabel(f'Seconds after {T0} (NVDA, Aug. 17, 2026)')
ax2.axvline(SNAP, color='#444', ls='--', lw=0.9)

fig.savefig(OUT, dpi=220, bbox_inches='tight')
print(OUT, len(rows), rows.source_action.value_counts().to_dict(), lo, hi)
