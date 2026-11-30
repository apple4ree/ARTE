import * as THREE from '/tick-pipeline/vendor/three.module.min.js';

// A shared presentation clock follows a saved parent and refinement proposal.
export function createArteScene(container,onSelect,record){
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
  const names=['후보 생성','발굴 구간 탐색','피드백·정제','전략 동결','Validation·Final'];
  const roots=[],borders=[],picks=[],titles=[],captions=[];
  for(let i=0;i<5;i++){
    const root=new THREE.Group();scene.add(root);roots.push(root);
    const border=new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(shape(4.2,3.5,.2).getPoints(64).map(p=>new THREE.Vector3(p.x,p.y,-.3))),new THREE.LineBasicMaterial({color:color.white,transparent:true,opacity:0}));root.add(border);borders.push(border);
    const hit=new THREE.Mesh(new THREE.PlaneGeometry(4.25,3.6),new THREE.MeshBasicMaterial({visible:false}));hit.position.z=3;hit.userData.stage=i;root.add(hit);picks.push(hit);
    titles.push(label(names[i],'machine-label',i));captions.push(label('','stage-caption'));
  }
  // Knowledge: observed feature names become a composable expression tree.
  const ideaCards=[];
  for(let i=0;i<3;i++){
    const g=new THREE.Group();roots[0].add(g);ideaCards.push(g);
    block(g,0,0,0,2.7,.46,.1,i===0?'amber':'dark',.07);
    for(let col=0;col<3;col++)block(g,-.8+col*.8,0,.1,.5,.055,.03,i===0?'base':'muted',.01);
  }
  stroke(roots[0],[[-1,-.8,0],[-1,-.45,0],[1,-.45,0],[1,-.8,0]],'amber',.025);
  block(roots[0],0,-.45,.05,.36,.26,.1,'amber',.05);
  [-1,1].forEach(x=>block(roots[0],x,-.95,.05,.9,.35,.1,'dark',.07));
  // Discovery: grid combinations are replayed and become rows in an order ledger.
  const trialCells=[];
  for(let row=0;row<4;row++)for(let col=0;col<6;col++){
    const mat=materials.mint.clone();const cell=block(roots[1],-1.35+col*.54,1.1-row*.4,.05,.31,.23,.1,mat,.035);trialCells.push({cell,mat,index:row*6+col});
  }
  const ledgerRows=[];
  for(let i=0;i<3;i++){
    const g=new THREE.Group();roots[1].add(g);ledgerRows.push(g);block(g,0,0,0,3.1,.26,.08,'dark',.035);
    [0,1,2,3].forEach(col=>block(g,-1.1+col*.72,0,.08,.4,.055,.025,'mint',.01));
  }
  // Feedback and Refinement are two successive agent calls.
  const feedbackCard=new THREE.Group();roots[2].add(feedbackCard);
  block(feedbackCard,-.35,.65,0,2.9,1.25,.15,'base',.14);
  for(let i=0;i<3;i++)block(feedbackCard,-.35,.95-i*.28,.12,2.2-i*.3,.065,.04,'mint',.015);
  const proposalCard=new THREE.Group();roots[2].add(proposalCard);
  block(proposalCard,.4,-.75,.2,2.8,.9,.16,'dark',.12);
  block(proposalCard,.4,-.75,.32,1.8,.16,.04,'amber',.03);
  [-.6,1.4].forEach(x=>stroke(proposalCard,[[x,-.5,.35],[x,-1,.35]],'white',.025));
  stroke(roots[2],[[-1.65,.2,0],[-1.65,-.75,0],[-1.15,-.75,0]],'mint',.02);
  // Frozen strategy bundles retain an identity; no result changes their expression.
  const frozenCards=[];
  for(let i=0;i<4;i++){
    const g=new THREE.Group();roots[3].add(g);frozenCards.push(g);
    block(g,0,0,0,2.8,1.65,.13,'base',.13);
    for(let row=0;row<3;row++)block(g,0,.45-row*.42,.12,1.9,.065,.04,'white',.015);
  }
  const lock=new THREE.Group();roots[3].add(lock);
  block(lock,.9,-.7,.9,.8,.65,.22,'amber',.1);
  stroke(lock,[[.65,-.4,.9],[.65,.02,.9],[1.15,.02,.9],[1.15,-.4,.9]],'amber',.06);
  // Validation and Final use the same frozen input, with separate result records.
  const resultRows=[];
  for(let band=0;band<2;band++)for(let row=0;row<3;row++){
    const mat=materials[band?'white':'mint'].clone();
    const cell=block(roots[4],0,1.1-band*1.8-row*.3,.1,2.9,.18,.1,mat,.03);resultRows.push({cell,mat,band,row});
  }
  const outputLabels=[label('Validation','output-label'),label('Final · 조건 고정','output-label')];
  let selected=0,time=0,dirty=true,visible=true,compact=false,routes=[];
  const routeGroup=new THREE.Group();scene.add(routeGroup);
  const routeLabels={candidate:label('진입식','route-label gold-route'),ledger:label('주문 장부','route-label mint-route'),revision:label('새 진입식 · 재탐색','route-label gold-route'),freeze:label('실행 가능한 부모·정제 후보','route-label secondary'),evaluation:label('동결 조건','route-label'),memory:label('Validation → 다음 연구의 기억','route-label memory-label secondary')};
  const ranges={candidate:[3.4,5],ledger:[8.6,10],revision:[15.8,18],freeze:[20.4,22],evaluation:[24.3,26],memory:[28,30]};
  function place(item,x,y){item.point.set(x,y,1);}
  function addRoute(key,points,mat,type){
    const {curve,mesh}=stroke(routeGroup,points.map(([x,y])=>[x,y,-.25]),mat,.02);
    mesh.material=materials[mat].clone();mesh.material.transparent=true;mesh.material.opacity=.25;
    const arrow=new THREE.Mesh(new THREE.ConeGeometry(.075,.2,3),materials[mat]);
    const end=curve.getPoint(.99),tangent=curve.getTangent(.99);arrow.position.copy(end);arrow.rotation.z=Math.atan2(tangent.y,tangent.x)-Math.PI/2;routeGroup.add(arrow);
    const packet=glyph(type,routeGroup);packet.scale.setScalar(.85);
    routes.push({key,curve,mesh,arrow,packet});
  }
  function rebuildRoutes(){
    routes.forEach(r=>{r.mesh.geometry.dispose();r.mesh.material.dispose();r.arrow.geometry.dispose();});routeGroup.clear();routes=[];
    if(!compact){
      addRoute('candidate',[[-11.85,0],[-9.15,0]],'amber','quote');
      addRoute('ledger',[[-4.85,0],[-2.15,0]],'mint','array');
      addRoute('revision',[[0,-1.8],[0,-3.65],[-7,-3.65],[-7,-1.8]],'amber','quote');
      addRoute('freeze',[[-7,1.8],[-7,3.55],[7,3.55],[7,1.8]],'white','array');
      addRoute('evaluation',[[9.15,0],[11.85,0]],'white','array');
      addRoute('memory',[[14,1.8],[14,5.35],[-14,5.35],[-14,1.8]],'mint','array');
      place(routeLabels.candidate,-10.5,.55);place(routeLabels.ledger,-3.5,.55);
      place(routeLabels.revision,-3.5,-4.1);place(routeLabels.freeze,0,4.05);place(routeLabels.evaluation,10.5,.55);place(routeLabels.memory,0,5.85);
    }else{
      addRoute('candidate',[[-2.85,9],[2.85,9]],'amber','quote');
      addRoute('ledger',[[5,7.15],[5,1.8]],'mint','array');
      addRoute('revision',[[7.15,0],[9.4,0],[9.4,9],[7.15,9]],'amber','quote');
      addRoute('freeze',[[4,7.15],[4,5.3],[-.8,5.3],[-.8,-4.7],[-5,-4.7],[-5,-7.2]],'white','array');
      addRoute('evaluation',[[-2.85,-9],[2.85,-9]],'white','array');
      addRoute('memory',[[5,-7.2],[5,-5.2],[-9.5,-5.2],[-9.5,11.6],[-5,11.6],[-5,10.8]],'mint','array');
      place(routeLabels.candidate,0,9.8);place(routeLabels.ledger,6.7,5);
      place(routeLabels.revision,9.4,-.5);place(routeLabels.freeze,-5,-4.1);place(routeLabels.evaluation,0,-8.3);place(routeLabels.memory,0,14);
    }
    routeLabels.revision.el.textContent=compact?'재탐색':'새 진입식 · 재탐색';
    routeLabels.freeze.el.textContent=compact?'동결할 조건':'실행 가능한 부모·정제 후보';
    routeLabels.memory.el.textContent=compact?'Validation → 기억':'Validation → 다음 연구의 기억';
    outputLabels.forEach((item,i)=>place(item,roots[4].position.x,roots[4].position.y+(i?-1.8:(compact?.7:1.4))));
  }
  function resize(){
    const w=container.clientWidth,h=container.clientHeight;if(!w||!h)return;
    renderer.setSize(w,h);compact=w<850;
    const positions=compact?[[-5,9],[5,9],[5,0],[-5,-9],[5,-9]]:[[-14,0],[-7,0],[0,0],[7,0],[14,0]];
    roots.forEach((root,i)=>{root.position.set(...positions[i],0);place(titles[i],positions[i][0],positions[i][1]+(compact?3:2.65));place(captions[i],positions[i][0],positions[i][1]-2.45);});
    let hw=compact?11.8:18.3,hh=compact?15.2:7.1;
    const aspect=w/h;if(aspect>hw/hh)hw=hh*aspect;else hh=hw/aspect;
    camera.left=-hw;camera.right=hw;camera.top=hh;camera.bottom=-hh;camera.updateProjectionMatrix();camera.updateMatrixWorld();
    rebuildRoutes();
    labelItems.forEach(({el,point})=>{const p=point.clone().project(camera);el.style.left=(p.x*.5+.5)*100+'%';el.style.top=(-p.y*.5+.5)*100+'%';});
    container.classList.toggle('compact-scene',compact);container.classList.toggle('short-scene',compact&&h<430);dirty=true;
  }
  const resizeObserver=new ResizeObserver(resize);resizeObserver.observe(container);resize();
  const visibilityObserver=new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;dirty=true;},{rootMargin:'50px'});visibilityObserver.observe(container);
  const raycaster=new THREE.Raycaster(),mouse=new THREE.Vector2();
  function hit(event){const rect=renderer.domElement.getBoundingClientRect();mouse.set((event.clientX-rect.left)/rect.width*2-1,-(event.clientY-rect.top)/rect.height*2+1);raycaster.setFromCamera(mouse,camera);return raycaster.intersectObjects(picks,false)[0];}
  renderer.domElement.addEventListener('click',event=>{const found=hit(event);if(found)onSelect(found.object.userData.stage);});
  renderer.domElement.addEventListener('pointermove',event=>{renderer.domElement.style.cursor=hit(event)?'pointer':'default';});
  const progress=(start,end)=>ease((time-start)/(end-start));
  function render(){
    if(!visible||!dirty)return;
    ideaCards.forEach((g,i)=>{g.position.set((1-progress(0,3))*(i-1)*.4,1.3-i*.55,0);g.scale.x=.6+.4*progress(0,3);});
    const search=time>=16?progress(18,20.4):progress(5,8.6);
    trialCells.forEach(({mat,index})=>{mat.emissiveIntensity=index/24<search?.25:.01;mat.color.setHex(index/24<search?color.mint:color.dark);});
    ledgerRows.forEach((g,i)=>{g.position.y=-.55-i*.36;g.scale.x=.1+.9*ease((search-.3-i*.1)/.4);});
    feedbackCard.scale.setScalar(.85+.15*progress(10,12));
    proposalCard.position.y=(1-progress(12,15.8))*.8;proposalCard.scale.x=.08+.92*progress(12,15.8);
    frozenCards.forEach((g,i)=>{g.position.set(.08*i,(i-1.5)*(.12+progress(21,24)*.15),.1*i);g.rotation.y=-.15;g.scale.setScalar(.75+.25*progress(21,24));});
    lock.scale.setScalar(.05+.95*progress(22.5,24.5));
    resultRows.forEach(({cell,mat,band,row})=>{const p=progress(band?27:25.5,band?28.2:26.7);cell.scale.x=.2+.8*ease((p-row*.18)/.6);mat.transparent=true;mat.opacity=.2+.8*p;});
    routes.forEach(({key,curve,mesh,packet})=>{
      const [start,end]=ranges[key],p=(time-start)/(end-start),active=p>=0&&p<=1;
      mesh.material.opacity=active?.95:time>end?.55:.17;packet.visible=active;
      if(active){packet.position.copy(curve.getPoint(p));packet.position.z=.5;}
    });
    borders.forEach((border,i)=>{border.material.opacity=i===selected?1:0;});
    captions[0].el.textContent='Knowledge Agent';
    captions[1].el.textContent=`${time>=16?record.child_trials:record.parent_trials}개 조합 · 재생`;
    captions[2].el.textContent='Feedback → Refinement';
    captions[3].el.textContent=`${record.frozen_count}개 조건 · Final 전 동결`;
    captions[4].el.textContent='';
    renderer.render(scene,camera);dirty=false;
  }
  return {render,setTime(value){time=value;dirty=true;},select(stage){selected=stage;titles.forEach(({el},i)=>el.setAttribute('aria-pressed',String(i===stage)));dirty=true;},dispose(){resizeObserver.disconnect();visibilityObserver.disconnect();renderer.dispose();}};
}
