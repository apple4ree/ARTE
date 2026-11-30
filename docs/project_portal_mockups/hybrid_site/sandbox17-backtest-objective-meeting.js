(() => {
  const slider=document.getElementById('fillSlider');
  const update=()=>{const percent=Number(slider.value),pnl=percent*100;document.getElementById('fillPercent').textContent=percent+'%';document.getElementById('moneyBarA').style.width=percent+'%';document.getElementById('moneyA').textContent=(pnl>0?'+':'')+pnl.toLocaleString('ko-KR')+'원';document.getElementById('choice').textContent=percent===0?'A 체결 없음 → B 선택':pnl>5000?'원화 순손익 기준 → A 선택':pnl<5000?'원화 순손익 기준 → B 선택':'원화 순손익 동률 · 각각 +5,000원';};
  slider.addEventListener('input',update);update();
  const buttons=[...document.querySelectorAll('[data-case]')],cases=[...document.querySelectorAll('.actual-case')];
  const show=id=>{buttons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.case===id)));cases.forEach(c=>c.hidden=c.id!=='case-'+id);};
  buttons.forEach(b=>b.addEventListener('click',()=>show(b.dataset.case)));show('8');
})();
