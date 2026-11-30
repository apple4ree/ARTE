import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root=path.dirname(fileURLToPath(import.meta.url));
const pages=["index.html","algorithm.html","trades.html","validation.html","profile.html"];
const failures=[];
const check=(value,label)=>{if(!value)failures.push(label)};

for(const name of pages){
  const file=path.join(root,name),source=fs.readFileSync(file,"utf8");
  check(/<!doctype html>/i.test(source),`${name} doctype`);
  check(/<html lang="ko">/i.test(source),`${name} language`);
  check(/name="viewport"/i.test(source),`${name} viewport`);
  check(/<main[\s>]/i.test(source),`${name} main landmark`);
  check(/DEMO|SYNTHETIC|가상|예시|시안|자리표시자/.test(source),`${name} demo or placeholder disclosure`);
  const ids=[...source.matchAll(/\sid="([^"]+)"/g)].map(match=>match[1]);
  check(ids.length===new Set(ids).size,`${name} duplicate IDs`);
  for(const match of source.matchAll(/(?:href|src)="([^"]+)"/g)){
    const target=match[1];
    if(/^(https?:|mailto:|#)/.test(target))continue;
    const resolved=path.resolve(path.dirname(file),target.split("#")[0]);
    check(fs.existsSync(resolved),`${name} missing ${target}`);
  }
}

const js=fs.readFileSync(path.join(root,"site.js"),"utf8");
const content=fs.readFileSync(path.join(root,"content.js"),"utf8");
const css=fs.readFileSync(path.join(root,"site.css"),"utf8");
const templateSources=[...pages.map(page=>fs.readFileSync(path.join(root,page),"utf8")),js,content].join("\n");
check(js.includes('page==="overview"'),"overview behavior");
check(js.includes('page==="algorithm"'),"algorithm behavior");
check(js.includes('page==="trades"'),"trade behavior");
check(js.includes("aria-pressed"),"interactive selection state");
check(content.includes("PERFORMANCE_TEMPLATE"),"central template content");
check(content.includes("STRATEGY-EXAMPLE"),"example strategy placeholder");
for(const forbidden of ["ABM-04","Adaptive Breadth","Atlas2","RUN 418","Run 418"]){
  check(!templateSources.includes(forbidden),`forbidden concrete example: ${forbidden}`);
}
check(css.includes("prefers-reduced-motion:reduce"),"reduced motion");
check(css.includes(":focus-visible"),"keyboard focus");
check(fs.existsSync(path.join(root,"INTEGRATION-GUIDE.md")),"integration guide");

if(failures.length){
  console.error(`FAIL · ${failures.length}`);
  failures.forEach(failure=>console.error(`- ${failure}`));
  process.exitCode=1;
}else console.log("PASS · 5 pages, local links, disclosures, accessibility states, and integration guide are consistent.");
