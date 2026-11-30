(function(){
  "use strict";
  const defaults={research:5,public:4,trade:5,risk:4,mobile:3};
  const directions=[
    {n:"01",name:"리서치 리포트",file:"research-report.html",scores:[5,3,3,4,3]},
    {n:"02",name:"차트 퍼스트",file:"chart-first.html",scores:[5,4,5,4,5]},
    {n:"03",name:"퀀트 터미널",file:"quant-terminal.html",scores:[5,1,3,3,2]},
    {n:"04",name:"운용 보고서",file:"fund-report.html",scores:[4,5,2,5,3]},
    {n:"05",name:"전략 스토리",file:"strategy-story.html",scores:[2,5,4,2,5]},
    {n:"06",name:"거래 리플레이",file:"trade-replay.html",scores:[4,2,5,4,3]},
    {n:"07",name:"알고리즘 비교",file:"algorithm-compare.html",scores:[5,2,2,4,3]},
    {n:"08",name:"퍼블릭 프로필",file:"public-profile.html",scores:[2,5,4,3,5]},
    {n:"09",name:"리스크 감사",file:"risk-audit.html",scores:[5,2,5,5,3]},
    {n:"10",name:"실험 노트북",file:"experiment-notebook.html",scores:[5,1,3,5,3]},
    {n:"11",name:"시장 국면 지도",file:"regime-map.html",scores:[5,2,5,4,3]},
    {n:"12",name:"거래 캘린더",file:"trade-calendar.html",scores:[4,2,5,3,5]}
  ];
  const form=document.getElementById("cmp-priority-form"),ranked=document.getElementById("cmp-ranked"),note=document.getElementById("cmp-ranked-note"),keys=Object.keys(defaults);
  function load(){try{return{...defaults,...JSON.parse(localStorage.getItem("quant-design-priorities")||"{}")}}catch(error){return{...defaults}}}
  function save(value){try{localStorage.setItem("quant-design-priorities",JSON.stringify(value))}catch(error){/* Local file storage may be unavailable. */}}
  function setForm(values){keys.forEach(key=>{const input=form.elements[key];input.value=values[key];input.closest("label").querySelector("output").value=values[key]})}
  function render(){const values=Object.fromEntries(keys.map(key=>[key,Number(form.elements[key].value)]));keys.forEach(key=>form.elements[key].closest("label").querySelector("output").value=values[key]);save(values);const weights=keys.map(key=>values[key]),total=weights.reduce((a,b)=>a+b,0);if(total===0){ranked.innerHTML="";note.textContent="하나 이상의 기준을 1 이상으로 올리면 추천을 계산합니다.";return}const results=directions.map(x=>({...x,fit:x.scores.reduce((sum,score,index)=>sum+score*weights[index],0)/(total*5)*100})).sort((a,b)=>b.fit-a.fit).slice(0,3);ranked.innerHTML=results.map((x,index)=>`<li><span>0${index+1}</span><a href="./variants/${x.file}"><b>${x.n} · ${x.name}</b></a><div><strong>${x.fit.toFixed(0)}%</strong><i style="--fit:${x.fit}%"></i></div></li>`).join("");note.textContent=`현재 가중치의 기본 화면 후보는 ${results[0].name}, 보완 모듈 후보는 ${results[1].name}·${results[2].name}입니다.`}
  form.addEventListener("input",render);
  document.getElementById("cmp-priority-reset").addEventListener("click",()=>{setForm(defaults);render()});
  setForm(load());render();
})();
