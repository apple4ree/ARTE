/* 주요 문구·수치·링크 교체용 단일 콘텐츠 파일 */
(function(){
  "use strict";
  const content={
    metrics:{netPnl:"$000,000",cumulative:"+00.00%",strategyCount:"0",sharpe:"0.00",maxDrawdown:"−00.00%",researchRecords:"00",cagr:"00.0%",profitFactor:"0.00",winRate:"00.0%",avgWin:"+0.00%",avgLoss:"−0.00%",avgHold:"0h 00m"},
    algorithm:{
      code:"STRATEGY-EXAMPLE",name:"Strategy Name Placeholder",version:"v0.0.0",kicker:"EXAMPLE BACKTEST · [MARKET] · [INTERVAL]",status:"EXAMPLE STATUS",period:"YYYY.MM.DD — YYYY.MM.DD",direction:"[LONG / SHORT]",interval:"[BAR INTERVAL]",updatedAt:"YYYY.MM.DD HH:MM TZ",
      description:"[여기에 알고리즘의 3~4줄 설명을 입력합니다.] Lorem ipsum dolor sit amet, consectetur adipiscing elit. 어떤 시장 현상을 관찰하고 어떤 방식으로 후보를 찾는지 설명하는 자리입니다.",
      hypothesis:"[여기에 검증할 시장 가설을 입력합니다.] 어떤 상태 변화가 미래 가격 경로와 연결되는지, 반증 가능한 문장으로 작성하는 자리입니다.",
      rules:["[규칙 01] 시장 상태 또는 거래 가능 구간을 정의합니다.","[규칙 02] 후보 신호와 진입 임계값을 설명합니다.","[규칙 03] 유동성·비용·체결 조건을 설명합니다.","[규칙 04] 부분 청산과 최종 청산 조건을 설명합니다.","[규칙 05] 일간 위험 한도와 거래 중지 조건을 설명합니다."],
      parameters:[["[Parameter A]","[value / unit]"],["[Parameter B]","[value / unit]"],["[Entry threshold]","[value]"],["[Initial risk]","[value]"],["[Max exposure]","[value]"],["[Cost model]","[description]"]]
    },
    strategies:[
      {code:"STRATEGY-01 · v0.0.0",name:"[예시 전략 A]",description:"Lorem ipsum dolor sit amet. 여기에 첫 번째 전략의 작동 원리와 현재 검증 상태를 입력합니다.",status:"EXAMPLE · VALIDATED",statusClass:"valid",href:"./algorithm.html",stats:[["NET","$000K"],["SHARPE","0.00"],["MAX DD","−00.00%"]]},
      {code:"RESEARCH-02 · YYYY-MM",name:"[예시 연구 주제 B]",description:"Lorem ipsum dolor sit amet. 아직 검증 중인 연구선의 질문과 다음 증거를 입력합니다.",status:"EXAMPLE · IN PROGRESS",statusClass:"",href:"./validation.html",stats:[["STAGE","DISCOVERY"],["INCLUDED","NO"]]},
      {code:"RESEARCH-03 · YYYY-MM",name:"[예시 연구 주제 C]",description:"Lorem ipsum dolor sit amet. 독립 검증 전 필요한 게이트나 데이터 계약을 설명합니다.",status:"EXAMPLE · OOS GATED",statusClass:"gate",href:"./validation.html",stats:[["REQUIRED","[N] CELLS"],["INCLUDED","NO"]]},
      {code:"EXPERIMENT-04 · YYYY-MM",name:"[예시 실패 실험 D]",description:"Lorem ipsum dolor sit amet. 실패한 결과와 다음 질문을 삭제하지 않고 남기는 카드입니다.",status:"EXAMPLE · NEGATIVE",statusClass:"fail",href:"./validation.html",stats:[["RESULT","NEGATIVE"],["NEXT","REVISE"]]}
    ],
    events:[
      {date:"YYYY.MM.DD",code:"STRATEGY-01",title:"[최근 결과 제목 예시]",description:"여기에 성과 갱신 또는 검증 판정을 한 줄로 설명합니다.",href:"./algorithm.html",link:"예시 결과 보기 →"},
      {date:"YYYY.MM.DD",code:"RESEARCH-02",title:"[연구 마일스톤 제목 예시]",description:"여기에 완료한 실험과 남은 불확실성을 설명합니다.",href:"./validation.html",link:"예시 기록 보기 →"},
      {date:"YYYY.MM.DD",code:"EXPERIMENT-04",title:"[실패 판정 제목 예시]",description:"여기에 실패 판정, 제외 이유와 다음 질문을 설명합니다.",href:"./validation.html",link:"예시 판정 보기 →"}
    ],
    runs:[
      {id:"RUN-EX-04",title:"[변경안 D]",description:"여기에 가장 최근 run의 변경점을 입력합니다.",metrics:[["RETURN","+00.00%"],["SHARPE","0.00"],["MAX DD","−00.00%"]]},
      {id:"RUN-EX-03",title:"[변경안 C]",description:"여기에 이전 run 대비 차이를 입력합니다.",metrics:[["RETURN","+00.00%"],["SHARPE","0.00"],["MAX DD","−00.00%"]]},
      {id:"RUN-EX-02",title:"[변경안 B]",description:"여기에 feature 또는 sizing 변경점을 입력합니다.",metrics:[["RETURN","+00.00%"],["SHARPE","0.00"],["MAX DD","−00.00%"]]},
      {id:"RUN-EX-01",title:"[Baseline]",description:"여기에 비교 기준선의 정의를 입력합니다.",metrics:[["RETURN","+00.00%"],["SHARPE","0.00"],["MAX DD","−00.00%"]]}
    ],
    notes:[
      {meta:"RESEARCH NOTE A · YYYY-MM",title:"[관련 연구 노트 A]",description:"Lorem ipsum dolor sit amet. 상세 방법론 문서의 요약을 입력합니다."},
      {meta:"RESEARCH NOTE B · YYYY-MM",title:"[관련 연구 노트 B]",description:"Lorem ipsum dolor sit amet. 검증 게이트 문서의 요약을 입력합니다."},
      {meta:"NEGATIVE RESULT · YYYY-MM",title:"[관련 실패 기록 C]",description:"Lorem ipsum dolor sit amet. 실패 판정과 다음 질문을 입력합니다."}
    ],
    researcher:{summary:"[여기에 3~4줄 연구자 소개를 입력합니다.] 연구 질문, 방법론적 관심사와 기록 원칙을 설명하는 자리입니다. Lorem ipsum dolor sit amet.",affiliation:"[대학원 / 전공 / 연구실]",contact:"[이메일 / GitHub / CV]"}
  };
  window.PERFORMANCE_TEMPLATE=content;
  const data=window.QUANT_DATA;
  if(data){
    Object.assign(data.algorithm,content.algorithm);
    const symbols=["ASSET-A","ASSET-B","ASSET-C","ASSET-D","ASSET-E"];
    data.trades.forEach((trade,index)=>{trade.id=`TRADE-EX-${String(index+1).padStart(2,"0")}`;trade.symbol=symbols[index];trade.note=`[예시 거래 설명 ${index+1}] 여기에 당시 신호, 진입 근거와 청산 이유를 입력합니다.`});
  }
})();
