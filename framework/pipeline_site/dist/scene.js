import * as THREE from './vendor/three.module.min.js';

// A recorded quote stays fixed while a shared 20-second clock explains its transformations.
export function createPipeline(container,onSelect){
  const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio,1.75));renderer.setClearColor(0,0);
  renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.toneMapping=THREE.ACESFilmicToneMapping;renderer.toneMappingExposure=1.2;
  renderer.domElement.setAttribute('aria-hidden','true');container.prepend(renderer.domElement);
  const scene=new THREE.Scene(),camera=new THREE.OrthographicCamera(-17,17,6,-6,.1,100);
  camera.position.set(0,0,40);camera.lookAt(0,0,0);
  scene.add(new THREE.HemisphereLight(0xf1ffec,0x183a30,2.5));
  const light=new THREE.DirectionalLight(0xffffff,3.4);light.position.set(-10,14,18);scene.add(light);
  const rim=new THREE.DirectionalLight(0x68c6ac,1.8);rim.position.set(12,-8,12);scene.add(rim);
  const color={mint:0x81dfc6,amber:0xf0be83,lime:0xd2ec9c,white:0xe3eee2,red:0xe99a94,dark:0x344e40,base:0x20372c,muted:0x78998a};
  const materials=Object.fromEntries(Object.entries(color).map(([key,value])=>[key,new THREE.MeshStandardMaterial({color:value,roughness:.42,metalness:.18,emissive:value,emissiveIntensity:key==='mint'||key==='lime'?.1:0})]));
  const ease=x=>{x=Math.max(0,Math.min(1,x));return x*x*(3-2*x);};
  function shape(w,h,r){
    r=Math.min(r,w/2,h/2);const s=new THREE.Shape(),x=-w/2,y=-h/2;
    s.moveTo(x+r,y);s.lineTo(x+w-r,y);s.quadraticCurveTo(x+w,y,x+w,y+r);
    s.lineTo(x+w,y+h-r);s.quadraticCurveTo(x+w,y+h,x+w-r,y+h);
    s.lineTo(x+r,y+h);s.quadraticCurveTo(x,y+h,x,y+h-r);s.lineTo(x,y+r);s.quadraticCurveTo(x,y,x+r,y);return s;
  }
  const geometries=new Map();
  function block(parent,x,y,z,w,h,d,mat='dark',radius=.12){
    const key=[w,h,d,radius].join(':');
    if(!geometries.has(key)){
      const g=new THREE.ExtrudeGeometry(shape(w,h,radius),{depth:d,bevelEnabled:true,bevelSize:.025,bevelThickness:.025,bevelSegments:2,curveSegments:6,steps:1});
      g.translate(0,0,-d/2);geometries.set(key,g);
    }
    const mesh=new THREE.Mesh(geometries.get(key),typeof mat==='string'?materials[mat]:mat);mesh.position.set(x,y,z);parent.add(mesh);return mesh;
  }
  const sphere=new THREE.SphereGeometry(1,12,10);
  function ball(parent,x,y,z,r,mat='amber'){
    const mesh=new THREE.Mesh(sphere,materials[mat]);mesh.position.set(x,y,z);mesh.scale.setScalar(r);parent.add(mesh);return mesh;
  }
  function stroke(parent,points,mat='muted',radius=.025){
    const vertices=points.map(p=>new THREE.Vector3(...p)),curve=new THREE.CurvePath();
    let previous=vertices[0];
    for(let i=1;i<vertices.length-1;i++){
      const corner=vertices[i],before=vertices[i-1],after=vertices[i+1];
      const r=Math.min(.38,corner.distanceTo(before)/3,corner.distanceTo(after)/3);
      const entry=corner.clone().add(before.clone().sub(corner).normalize().multiplyScalar(r));
      const exit=corner.clone().add(after.clone().sub(corner).normalize().multiplyScalar(r));
      curve.add(new THREE.LineCurve3(previous,entry));curve.add(new THREE.QuadraticBezierCurve3(entry,corner,exit));previous=exit;
    }
    curve.add(new THREE.LineCurve3(previous,vertices.at(-1)));
    const mesh=new THREE.Mesh(new THREE.TubeGeometry(curve,64,radius,6,false),materials[mat]);parent.add(mesh);return {curve,mesh};
  }
  function glyph(type,parent=scene){
    const g=new THREE.Group();parent.add(g);
    if(type==='trade'){[-.16,.16].forEach((x,i)=>ball(g,x,i?.1:-.1,0,.12,'amber'));}
    else if(type==='feature'){
      [.25,.48,.35].forEach((h,i)=>block(g,-.2+i*.2,h/2-.2,0,.11,h,.08,'lime',.035));
    }else{
      block(g,0,0,0,.59,.55,.1,type==='reject'?'red':type==='array'?'mint':'dark',.08);
      for(let row=0;row<3;row++)for(let col=0;col<2;col++)block(g,-.14+col*.28,.16-row*.16,.08,.16,.06,.035,type==='reject'?'white':type==='array'?'base':'mint',.015);
    }
    return g;
  }
  const labels=document.createElement('div');labels.className='monitor-labels';container.append(labels);
  const labelItems=[];
  function label(text,className='route-label',stage){
    const el=document.createElement(stage===undefined?'span':'button');el.className=className;
    if(stage!==undefined){el.dataset.stage=stage;el.innerHTML=`<small>0${stage+1}</small><strong>${text}</strong>`;el.addEventListener('click',()=>onSelect(stage));}
    else el.textContent=text;
    labels.append(el);const item={el,point:new THREE.Vector3()};labelItems.push(item);return item;
  }
  const names=['수집 원본','정제','시간 정렬','지표 계산','적재·활용'];
  const roots=[],borders=[],picks=[],titles=[],captions=[];
  for(let i=0;i<5;i++){
    const root=new THREE.Group();scene.add(root);roots.push(root);
    const points=shape(4.25,3.7,.2).getPoints(64).map(p=>new THREE.Vector3(p.x,p.y,-.3));
    const border=new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(points),new THREE.LineBasicMaterial({color:color.white,transparent:true,opacity:0}));root.add(border);borders.push(border);
    const hit=new THREE.Mesh(new THREE.PlaneGeometry(4.3,3.8),new THREE.MeshBasicMaterial({visible:false}));hit.position.z=2;hit.userData.stage=i;root.add(hit);picks.push(hit);
    titles.push(label(names[i],'machine-label',i));
    captions.push(label('','stage-caption'));
  }
  // The source quote unfolds from record fields; amber rows represent its trades.
  const records=[];
  for(let i=0;i<4;i++){
    const row=new THREE.Group();roots[0].add(row);records.push(row);
    block(row,0,0,0,3.45,.48,.12,i===1?'mint':'dark',.07);
    block(row,-1.35,0,.13,.12,.21,.04,i===1?'base':'amber',.02);
    for(let col=0;col<3;col++)block(row,-.78+col*.82,0,.13,.58,.075,.04,i===1?'base':'muted',.01);
  }
  const sourceOutline=new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(shape(3.62,.64,.09).getPoints(32).map(p=>new THREE.Vector3(p.x,p.y,.2))),new THREE.LineBasicMaterial({color:color.white}));roots[0].add(sourceOutline);

  // Valid record fields become the actual ten-level book, using a shared quantity scale.
  const bookBars=[];
  block(roots[1],0,0,-.1,.025,2.7,.03,'muted',.01);
  for(let side=0;side<2;side++)for(let level=0;level<10;level++){
    const item=block(roots[1],0,1.25-level*.27,.1,1,.15,.1,side?'amber':'mint',.025);
    bookBars.push({item,side,level,target:0});
  }
  const filterSweep=block(roots[1],0,1.45,.4,3.7,.035,.035,'white',.01);
  const reject=glyph('reject');

  // Trade dots join the selected row of a quote-indexed array.
  const alignCells=[];
  const arraySheet=new THREE.Group();roots[2].add(arraySheet);
  arraySheet.rotation.x=.25;arraySheet.rotation.y=-.15;
  block(arraySheet,0,-.25,-.12,3.6,2.35,.1,'base',.12);
  for(let row=0;row<4;row++)for(let col=0;col<6;col++){
    const mat=materials[col>3?'amber':'mint'].clone();
    const item=block(arraySheet,-1.4+col*.56,.53-row*.53,.05,.38,.24,.08,mat,.035);alignCells.push({item,mat,row,col});
  }
  const rowOutline=new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(shape(3.5,.43,.06).getPoints(32).map(p=>new THREE.Vector3(p.x,p.y,.2))),new THREE.LineBasicMaterial({color:color.white}));rowOutline.position.y=0;arraySheet.add(rowOutline);
  stroke(roots[2],[[-1.6,1.36,0],[1.6,1.36,0]],'muted',.015);
  const tradeDots=Array.from({length:6},()=>ball(roots[2],0,1.36,.1,.09,'amber'));

  // The two operands are quantities from the same best bid and ask.
  const operandBars=[];
  [-.8,.8].forEach((x,i)=>{
    const item=block(roots[3],x,0,.1,.68,1,.25,i?'amber':'mint',.06);operandBars.push(item);
    block(roots[3],x,-1.2,-.1,1.05,.035,.04,'muted',.01);
  });
  const resultCell=block(roots[3],0,1.25,.1,2.8,.55,.16,'lime',.07);
  const calcLinks=[stroke(roots[3],[[-.8,-.2,0],[-.8,.6,0],[0,1,0]],'mint',.025),stroke(roots[3],[[.8,-.2,0],[.8,.6,0],[0,1,0]],'amber',.025)];

  // Array layers are reused; a Parquet column is selected for a query.
  const stack=[];
  for(let i=0;i<3;i++){
    const layer=new THREE.Group();roots[4].add(layer);stack.push(layer);layer.rotation.x=.48;layer.rotation.y=-.2;
    block(layer,0,0,0,3.1,.72,.12,'base',.08);
    for(let col=0;col<6;col++)block(layer,-1.25+col*.5,0,.1,.31,.35,.06,'mint',.03);
    layer.children.forEach(mesh=>{mesh.material=mesh.material.clone();mesh.material.transparent=true;});
  }
  const tableCells=[];
  for(let row=0;row<3;row++)for(let col=0;col<6;col++){
    const mat=materials[col===3?'lime':'muted'].clone();
    const item=block(roots[4],-1.3+col*.52,-.75-row*.32,.1,.33,.18,.07,mat,.03);tableCells.push({item,mat,row,col});
  }
  const queryColumn=block(roots[4],.26,-1.07,.22,.43,1.02,.02,'lime',.04);
  queryColumn.material=materials.lime.clone();queryColumn.material.transparent=true;queryColumn.material.opacity=.16;

  let routes=[],compact=false,selected=0,clock=0,running=true,dirty=true,visible=true;
  let journey=0,frame=null;
  const routeGroup=new THREE.Group();scene.add(routeGroup);
  const routesText={quote:label('호가'),valid:label('유효 호가'),array:label('정렬된 배열'),trade:label('체결이 합류','route-label amber-route'),cache:label('배열 → NPZ','route-label mint-route'),feature:label('계산된 지표','route-label lime-route'),reject:label('장전 예시 · 제외','route-label red-route'),npz:label('NPZ · 배열 재사용','output-label mint-route'),parquet:label('Parquet · 지표 조회','output-label lime-route')};
  const carrierGroup=new THREE.Group();scene.add(carrierGroup);
  const carrierForms=Object.fromEntries(['quote','array','feature'].map(type=>[type,glyph(type,carrierGroup)]));
  const carrierOutline=new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(shape(.85,.78,.1).getPoints(32).map(p=>new THREE.Vector3(p.x,p.y,.2))),new THREE.LineBasicMaterial({color:color.white}));carrierGroup.add(carrierOutline);
  const routeTimes={quote:[2.6,3.6],valid:[6,7],trade:[7.3,9.8],array:[10.8,12],cache:[10.8,16.4],feature:[15.5,17]};
  function addRoute(key,points,type,mat,count=2){
    const {curve,mesh}=stroke(routeGroup,points.map(([x,y])=>[x,y,-.25]),mat,.018);
    mesh.material=materials[mat].clone();mesh.material.transparent=true;mesh.material.opacity=.25;
    const arrow=new THREE.Mesh(new THREE.ConeGeometry(.08,.2,3),materials[mat]);
    const end=curve.getPoint(.99),dir=curve.getTangent(.99);arrow.position.copy(end);arrow.rotation.z=Math.atan2(dir.y,dir.x)-Math.PI/2;routeGroup.add(arrow);
    const tokens=Array.from({length:count},(_,i)=>{const item=glyph(type,routeGroup);item.scale.setScalar(.6);return {item,offset:i/count};});
    routes.push({key,curve,mesh,arrow,tokens,type,duration:Math.max(1.4,curve.getLength()/3.5)});
  }
  function locate(item,x,y){item.point.set(x,y,1);}
  function rebuildRoutes(){
    routes.forEach(route=>{route.mesh.geometry.dispose();route.mesh.material.dispose();route.arrow.geometry.dispose();});routeGroup.clear();routes=[];
    const [s,f,a,c,o]=roots.map(root=>root.position);
    if(!compact){
      addRoute('quote',[[s.x+2.15,0],[f.x-2.15,0]],'quote','mint');
      addRoute('valid',[[f.x+2.15,0],[a.x-2.15,0]],'quote','mint');
      addRoute('array',[[a.x+2.15,0],[c.x-2.15,0]],'array','mint');
      addRoute('trade',[[s.x,-1.85],[s.x,-3.8],[a.x-.9,-3.8],[a.x-.9,-1.85]],'trade','amber',4);
      addRoute('cache',[[a.x+1.3,1.85],[a.x+1.3,4.1],[o.x-2.8,4.1],[o.x-2.8,.85],[o.x-2.15,.85]],'array','mint',3);
      addRoute('feature',[[c.x+2.15,0],[o.x-2.7,0],[o.x-2.7,-1.05],[o.x-2.15,-1.05]],'feature','lime');
      locate(routesText.quote,-10.5,.55);locate(routesText.valid,-3.5,.55);locate(routesText.array,3.5,.55);
      locate(routesText.trade,-6.6,-4.35);locate(routesText.cache,7,4.65);locate(routesText.feature,10.5,-1.85);locate(routesText.reject,f.x,-3.1);
    }else{
      addRoute('quote',[[-2.85,9],[2.85,9]],'quote','mint');
      addRoute('valid',[[5,7.15],[5,1.85]],'quote','mint');
      addRoute('trade',[[-5,7.15],[-5,.9],[-3,0],[2.85,0]],'trade','amber',3);
      addRoute('array',[[3.8,-1.85],[3.8,-3.5],[-4,-3.5],[-5,-7.15]],'array','mint',3);
      addRoute('cache',[[7.15,0],[9.1,0],[9.1,-8.15],[7.15,-8.15]],'array','mint',3);
      addRoute('feature',[[-2.85,-9],[-.8,-9],[1,-10.05],[2.85,-10.05]],'feature','lime');
      locate(routesText.quote,0,9.7);locate(routesText.valid,6.4,5);locate(routesText.array,-1.2,-2.8);
      locate(routesText.trade,-5,3.2);locate(routesText.cache,9,-4.6);locate(routesText.feature,0,-9.5);locate(routesText.reject,8.7,5.2);
    }
    routesText.cache.el.textContent=compact?'NPZ':'배열 → NPZ';
    locate(routesText.npz,o.x,o.y+(compact?(container.clientHeight<420?.7:1.05):1.8));locate(routesText.parquet,o.x,o.y-2);
  }
  function projectLabels(){
    labelItems.forEach(({el,point})=>{const p=point.clone().project(camera);el.style.left=(p.x*.5+.5)*100+'%';el.style.top=(-p.y*.5+.5)*100+'%';});
  }
  function resize(){
    const w=container.clientWidth,h=container.clientHeight;if(!w||!h)return;
    renderer.setSize(w,h);compact=w<850;
    const positions=compact?[[-5,9],[5,9],[5,0],[-5,-9],[5,-9]]:[[-14,0],[-7,0],[0,0],[7,0],[14,0]];
    roots.forEach((root,i)=>{root.position.set(...positions[i],0);locate(titles[i],positions[i][0],positions[i][1]+(compact?3:2.7));locate(captions[i],positions[i][0],positions[i][1]-2.48);});
    let halfWidth=compact?11.5:18.3,halfHeight=compact?14.5:6.2;
    const aspect=w/h;if(aspect>halfWidth/halfHeight)halfWidth=halfHeight*aspect;else halfHeight=halfWidth/aspect;
    camera.left=-halfWidth;camera.right=halfWidth;camera.top=halfHeight;camera.bottom=-halfHeight;camera.updateProjectionMatrix();camera.updateMatrixWorld();
    rebuildRoutes();projectLabels();container.classList.toggle('compact-monitor',compact);container.classList.toggle('short-monitor',compact&&h<420);dirty=true;
  }
  const resizeObserver=new ResizeObserver(resize);resizeObserver.observe(container);resize();
  const visibilityObserver=new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;dirty=true;},{rootMargin:'80px'});visibilityObserver.observe(container);
  const raycaster=new THREE.Raycaster(),mouse=new THREE.Vector2();
  function hit(event){const rect=renderer.domElement.getBoundingClientRect();mouse.set((event.clientX-rect.left)/rect.width*2-1,-(event.clientY-rect.top)/rect.height*2+1);raycaster.setFromCamera(mouse,camera);return raycaster.intersectObjects(picks,false)[0];}
  renderer.domElement.addEventListener('click',event=>{const found=hit(event);if(found)onSelect(found.object.userData.stage);});
  renderer.domElement.addEventListener('pointermove',event=>{renderer.domElement.style.cursor=hit(event)?'pointer':'default';});
  const phase=(time,start,end)=>ease((time-start)/(end-start));
  function render(dt){
    if(!visible||(!running&&!dirty))return;
    if(running)clock+=dt;
    const guided=journey!==null,t=guided?journey:20;
    const enter=guided?phase(t,0,1.6):1;
    records.forEach((row,i)=>{row.position.set((1-enter)*(i-1.5)*.35,1.13-i*.73,0);row.scale.x=.5+enter*.5;});
    sourceOutline.position.y=records[1].position.y;
    routesText.reject.el.hidden=compact||!guided||t<4.4||t>=6.6;
    const bookProgress=guided?phase(t,3.6,5.8):1;
    bookBars.forEach(bar=>{const width=Math.max(.025,bar.target*bookProgress);bar.item.scale.x=width;bar.item.position.x=(bar.side?1:-1)*(.09+width/2);});
    filterSweep.position.y=1.45-bookProgress*2.9;filterSweep.visible=guided&&t>=3.6&&t<6;
    reject.visible=guided&&t>=4.4&&t<6.6;
    if(reject.visible){const p=phase(t,4.4,6.6),f=roots[1].position;reject.position.set(f.x+(compact?2.9*p:0),f.y-1.4-(compact?.3:1)*p,.5);reject.scale.setScalar(.8*(1-.5*p));}
    const aligned=guided?phase(t,8.2,10.8):1;
    alignCells.forEach(({item,mat,row,col})=>{const fill=row===1?phase(aligned, col/9,.45+col/11):1;item.scale.setScalar(row===1?.15+.85*fill:.7);mat.emissiveIntensity=row===1?.25:.02;});
    tradeDots.forEach((dot,i)=>{dot.visible=!!frame&&i<frame.trades.length;const p=guided?phase(t,7.3+i*.2,9.2+i*.2):1;dot.position.set(-1.5+i*.5+(1-p)*-.7,1.36-p*1.3,.3);dot.scale.setScalar(.09*(1-p*.25));});
    const calc=guided?phase(t,12,14.7):1;
    operandBars.forEach((bar,i)=>{const qty=frame?(i?frame.ask_qty[0]:frame.bid_qty[0]):0,max=frame?Math.max(frame.bid_qty[0],frame.ask_qty[0],1):1,h=Math.max(.04,qty/max*1.8*calc);bar.scale.y=h;bar.position.y=-1.2+h/2;});
    calcLinks.forEach(link=>{link.mesh.visible=t>=13||!guided;});
    resultCell.scale.x=Math.max(.025,guided?phase(t,14,15.5):1);
    const cached=guided?phase(t,16.4,17.5):1,read=guided?phase(t,18.1,19.6):.5+.5*Math.sin(clock);
    stack.forEach((layer,i)=>{layer.children.forEach(mesh=>{mesh.material.opacity=.12+cached*.88;});layer.position.set(-.15, .2+i*.33+(i===2?read*.45:0),.1+i*.07);layer.scale.setScalar(.75+.25*cached);if(i===2){layer.rotation.x=.48-read*.3;layer.scale.x*=1+read*.18;}});
    const stored=guided?phase(t,17,18.2):1;
    tableCells.forEach(({item,mat,row,col})=>{item.scale.y=.5+.5*phase(stored,row*.18,.5+row*.2);mat.transparent=true;mat.opacity=.15+stored*.85;mat.emissiveIntensity=col===3?read*.6:.02;});
    queryColumn.visible=stored>.9;queryColumn.material.opacity=.06+read*.2;
    let tracked=false;
    routes.forEach(({key,curve,mesh,tokens,duration})=>{
      const [start,end]=routeTimes[key],active=!guided||(t>=start&&t<=end),done=guided&&t>end;
      mesh.material.opacity=active?.85:done?.55:.18;
      tokens.forEach(({item,offset},i)=>{
        let p=guided?(t-start)/(end-start):((clock/duration+offset)%1);
        if(guided&&key==='trade')p=(t-start-i*.35)/(end-start-.8);
        item.visible=active&&p>=0&&p<=1&&(!guided||i===0||key==='trade')&&(key!=='trade'||!!frame?.trades.length);
        if(!item.visible)return;
        const point=curve.getPoint(Math.max(0,Math.min(1,p)));item.position.copy(point);item.position.z=.5;item.scale.setScalar(.63);
        if(guided&&['quote','valid','array','feature'].includes(key)&&i===0){
          carrierGroup.position.copy(item.position);carrierGroup.scale.setScalar(.85);item.visible=false;
          Object.entries(carrierForms).forEach(([type,form])=>{form.visible=type===(key==='array'?'array':key==='feature'?'feature':'quote');});
          tracked=true;
        }
      });
    });
    carrierGroup.visible=tracked;
    const visited=[0,3.6,7,12,17];
    roots.forEach((root,i)=>{const active=i===selected;borders[i].material.opacity=active?1:0;titles[i].el.classList.toggle('stage-complete',guided&&t>=visited[i+1]);captions[i].el.style.opacity=guided&&t<visited[i]?'0.4':'1';});
    captions[3].el.textContent=guided&&t<14?'1호가 매수·매도 잔량':frame?.features.book_imbalance==null?'결측':frame.features.book_imbalance.toFixed(4);
    renderer.render(scene,camera);dirty=false;
  }
  return {
    render,
    setFrame(index,data){
      frame=data.frames[index];
      const max=Math.max(...frame.bid_qty,...frame.ask_qty,1);
      bookBars.forEach(bar=>{bar.target=(bar.side?frame.ask_qty[bar.level]:frame.bid_qty[bar.level])/max*1.7;});
      captions[0].el.textContent=`${frame.clock.slice(0,8)} · 호가`;
      captions[1].el.textContent='10단계 가격·잔량';
      captions[2].el.textContent=`체결 ${frame.trades.length}건 → 한 행`;
      captions[3].el.textContent=frame.features.book_imbalance==null?'결측':frame.features.book_imbalance.toFixed(4);
      captions[4].el.textContent='';
      dirty=true;
    },
    setJourney(time){journey=time;dirty=true;},
    select(stage){selected=stage;titles.forEach(({el},i)=>el.setAttribute('aria-pressed',String(i===stage)));dirty=true;},
    setRunning(value){running=value;dirty=true;},restart(){clock=0;dirty=true;},
    dispose(){resizeObserver.disconnect();visibilityObserver.disconnect();renderer.dispose();}
  };
}
