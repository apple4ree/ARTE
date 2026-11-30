from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle
import numpy as np

OUT = Path(__file__).resolve().parent / "academic"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7,
                     "pdf.fonttype": 42, "svg.fonttype": "none"})
fig, axs = plt.subplots(2, 2, figsize=(3.25, 2.65))
fig.subplots_adjust(left=.015, right=.985, bottom=.025, top=.985, wspace=.09, hspace=.12)
blue, red, green, ink = "#0F4D92", "#B64342", "#5E9E5E", "#272727"
for ax in axs.flat:
    ax.set(xlim=(0,1), ylim=(0,1))
    ax.axis("off")
    ax.add_patch(FancyBboxPatch((.01,.01),.98,.98,boxstyle="round,pad=0,rounding_size=.04",
                              facecolor="#F6F7F8",edgecolor="#BDBDBD",linewidth=.7))
def title(ax, s): ax.text(.07,.89,s,fontsize=7.3,weight="bold",color=ink)
def text(ax,x,y,s,**kw): ax.text(x,y,s,fontsize=6.8,color=ink,**kw)

a=axs[0,0]; title(a,"a  Queue-aware entry")
text(a,.07,.68,"BID1")
for i in range(4):
    a.add_patch(Rectangle((.09+i*.17,.43),.14,.15,facecolor="#CFCECE" if i<3 else "#E4EDF7",
                         edgecolor="#9E9E9E" if i<3 else blue,linewidth=.8 if i<3 else 1.3))
text(a,.30,.31,"ahead",ha="center")
text(a,.67,.31,"our order",ha="center")
a.annotate("",xy=(.84,.505),xytext=(.96,.505),arrowprops=dict(arrowstyle="->",color=blue,lw=1))
text(a,.5,.11,"Wait for eligible volume",ha="center")

a=axs[0,1]; title(a,"b  Bid / ask dynamics")
x=np.array([.09,.21,.34,.46,.60,.72,.87])
y=np.array([.50,.55,.48,.60,.57,.65,.60])
a.plot(x,y,drawstyle="steps-post",color=blue,lw=1.2)
a.plot(x,y+.13,drawstyle="steps-post",color=red,lw=1.2)
a.text(.09,.30,"BID1",color=blue,fontsize=6.8)
a.text(.55,.30,"ASK1",color=red,fontsize=6.8)
text(a,.5,.11,"Prices and available depth",ha="center")

a=axs[1,0]; title(a,"c  Exit / session close")
a.plot([.09,.23,.38,.52,.63,.75],[.47,.62,.68,.56,.60,.43],color=blue,lw=1.2)
a.axvline(.77,ymin=.35,ymax=.76,color="#767676",ls=":",lw=.9)
a.scatter([.52],[.56],marker="v",s=24,facecolor="#AADCA9",edgecolor=green,zorder=3)
text(a,.38,.78,"exit",ha="center")
text(a,.78,.26,"close",ha="center")
a.annotate("",xy=(.94,.43),xytext=(.79,.43),arrowprops=dict(arrowstyle="->",color=blue,lw=1))
text(a,.5,.11,"Retain unliquidated shares",ha="center")

a=axs[1,1]; title(a,"d  Net outcome")
text(a,.5,.67,"Executed prices",ha="center")
text(a,.5,.48,"minus fees and taxes",ha="center")
a.plot([.12,.88],[.36,.36],color="#BDBDBD",lw=.7)
text(a,.5,.22,"Net profit / loss",ha="center",weight="bold")
a.text(.5,.07,"Spread included in prices",ha="center",fontsize=6.4,color="#767676")
OUT.mkdir(exist_ok=True)
fig.savefig(OUT/"execution_summary.pdf")
fig.savefig(OUT/"execution_summary.png",dpi=300)
plt.close(fig)
