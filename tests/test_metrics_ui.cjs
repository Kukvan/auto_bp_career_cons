const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const root='src/career_agent/static/';
class Element{
 constructor(){this.children=[];this.value='';this.textContent='';this.hidden=false;this.disabled=false;}
 append(node){this.children.push(node);}replaceChildren(){this.children=[];}setAttribute(){}scrollIntoView(){}
}
const elements=new Map([...fs.readFileSync(root+'metrics.html','utf8').matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new Element()]));
elements.get('period').value='30';elements.get('journal-filter').value='all';
const jobs=[{job_ref:'J-one',case_ref:'C-one',status:'failed',started_at:'2026-12-10T12:00:00Z',ended_at:'2026-12-10T12:00:10Z',completed:0,total:1,step:'compare',error_code:'invalid_json'},
 {job_ref:'J-two',case_ref:'C-one',status:'stopped',started_at:'2026-12-10T13:00:00Z',ended_at:'2026-12-10T13:00:10Z',completed:0,total:1,step:'compare',error_code:null}];
const view={generated_at:'2026-12-12T00:00:00Z',stock:{cases:1,full_vacancies:1,open_feedback:0},quality:{},previous:{metrics:[]},
 current:{period:{start:'2026-11-12T00:00:00Z',end:'2026-12-12T00:00:00Z'},counts:{failed:1,stopped:1},outcomes:1,cohort_size:2,
 metrics:[{id:'failure_rate',title:'Доля неуспешных исходов',value:100,unit:'%',numerator:1,denominator:1,direction:'down',group:'flow',target:5},
 {id:'assessment_coverage',title:'Полнота сопоставления',value:null,unit:'%',numerator:0,denominator:0,direction:'up',group:'stock',target:90}],
 journal:jobs,daily:[{day:'2026-12-10',counts:{failed:1,stopped:1}}],error_groups:[{code:'invalid_json',step:'compare',count:1}]}};
const context=vm.createContext({document:{getElementById:id=>elements.get(id),createElement:()=>new Element()},
 fetch:async()=>({ok:true,json:async()=>({views:{'30':view,'7':view},snapshot:{}})})});
vm.runInContext(fs.readFileSync(root+'metrics.js','utf8'),context);
const allText=e=>[e.textContent,...e.children.flatMap(allText)].join(' ');
setImmediate(()=>{
 assert(allText(elements.get('flow-metrics')).includes('100'));
 assert(allText(elements.get('stock-metrics')).includes('Нет данных'));
 assert(allText(elements.get('attention')).includes('Неуспешных исходов: 1'));
 assert(allText(elements.get('journal')).includes('J-one'));
 assert(allText(elements.get('journal')).includes('J-two'));
 elements.get('error-groups').children[0].onclick();
 assert(allText(elements.get('journal')).includes('J-one'));
 assert(!allText(elements.get('journal')).includes('J-two'));
 elements.get('clear-error').onclick();
 elements.get('journal-filter').value='stopped';elements.get('journal-filter').onchange();
 assert(allText(elements.get('journal')).includes('J-two'));
 assert(!allText(elements.get('journal')).includes('J-one'));
 assert(allText(elements.get('flow-metrics')).includes('Расчёт: 1 / 1'));
 console.log('Metrics dashboard checks passed');
});
