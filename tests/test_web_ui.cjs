// DOM behavior checks without external libraries; visual browser QA is separate.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.join(__dirname, '../src/career_agent/static');
class Element {
  constructor(){this.children=[];this.value='';this.checked=false;this.hidden=false;this.classList={toggle(){}};}
  append(child){this.children.push(child);}
  replaceChildren(){this.children=[];}
  addEventListener(){}
}
const elements = new Map([...fs.readFileSync(path.join(root, 'index.html'), 'utf8').matchAll(/id="([^"]+)"/g)]
  .map(match=>[match[1],new Element()]));
const context = vm.createContext({document:{getElementById:id=>elements.get(id),createElement:()=>new Element()},
  window:{addEventListener(){}},confirm:()=>true,
  fetch:async url=>({ok:true,json:async()=>url==='/api/session'?{token:'test'}:[]})});
vm.runInContext(fs.readFileSync(path.join(root,'app.js'),'utf8'),context);
setImmediate(()=>{
  const state={case_id:'synthetic',revision:2,goal:{role:'NLP'},ready_for_analysis:true,
    status:'draft',missing_fields:[],competencies:[],matches:[],gaps:[],issues:[],events:[],
    resume_analysis:{summary:'<img src=x onerror=alert(1)>',normalization_version:'candidate-taxonomy-1',
      validation_warnings:['Unsupported quote discarded'],
      source_revision:2,experience:[{role:'ML Engineer',organization:'Synthetic Lab',
        achievements:[{text:'F1 from 0.71 to 0.86; latency 2–3 seconds.'},{text:'Recall@5 88%; MRR 93%.'}]}],
      experience_source_text:'Synthetic source with metrics',experience_extraction_version:'experience-source-1',
      projects:[],skills:[{skill_id:'python',label:'Python',evidence_quote:'Python PyTorch'},
        {skill_id:'pytorch',label:'PyTorch',evidence_quote:'Python PyTorch'},
        {skill_id:'python',label:'Python',evidence_quote:'Python PyTorch'}],
      languages:[{label:'Английский',proficiency:'B2'},{label:'Русский',proficiency:null}],uncertainties:[]}};
  context.testState=state;
  vm.runInContext('fill(testState)',context);
  assert.equal(elements.get('analyze').hidden,false);
  assert.equal(elements.get('analyze').disabled,true);
  elements.get('external-consent').checked=true;
  vm.runInContext('controls()',context);
  assert.equal(elements.get('analyze').disabled,false);
  assert.equal(elements.get('profile').hidden,false);
  assert(elements.get('profile').children.some(child=>child.textContent===state.resume_analysis.summary));
  assert(elements.get('profile').children.some(child=>child.children.some(item=>item.textContent==='Unsupported quote discarded')));
  assert(elements.get('profile').children.some(child=>child.children.some(item=>item.textContent==='Recall@5 88%; MRR 93%.')));
  assert(elements.get('profile').children.some(child=>child.children.some(item=>item.textContent==='F1 from 0.71 to 0.86; latency 2–3 seconds.')));
  const tags=elements.get('profile').children.find(child=>child.className==='skill-tags');
  assert.deepEqual(tags.children.map(child=>child.textContent),['Python','PyTorch']);
  const allText=element=>[element.textContent||'',...element.children.flatMap(allText)];
  const texts=allText(elements.get('profile'));
  assert(!texts.some(text=>text.includes('уровень не подтверждён')));
  assert(!texts.includes('Python PyTorch'));
  assert(texts.includes('Английский · B2 (по резюме)'));
  assert(texts.includes('Русский'));
  state.goal.approved_at='2026-01-01T00:00:00+00:00';
  state.vacancies=[{vacancy_id:'v1',title:'Synthetic role',employer_name:'Synthetic employer',
    source_url:'https://example.invalid/1',source_text:'Requirements: Python, Docker',extraction_warnings:[],
    requirements:[{skill_id:'python',label:'Python',must_have:true,source_text:'Requirements: Python, Docker'},
                  {skill_id:'docker',label:'Docker',must_have:false,source_text:'Nice to have: Docker'}]}];
  state.comparisons=[{vacancy_id:'v1',all_requirements:{numerator:1,denominator:2,unknown_count:1},
    must_have:{numerator:1,denominator:1,unknown_count:0}}];
  state.matches=[{vacancy_id:'v1',skill_id:'python',status:'full'},{vacancy_id:'v1',skill_id:'docker',status:'unknown'}];
  state.vacancies[0].conditions={employment_type:{value:'Полная занятость',status:'stated'},work_format:{value:'на месте работодателя',status:'stated'}};
  state.comparisons[0].condition_checks=[{field:'work_format',status:'conflict',candidate_value:'Удалённо',explanation:'Указан офисный формат.'}];
  state.gaps=[{skill_id:'docker',types:['not_verified']}];
  vm.runInContext('fill(testState)',context);
  assert.equal(elements.get('market').hidden,false);
  assert.equal(elements.get('compare').disabled,false);
  const marketText=allText(elements.get('market-results'));
  assert(marketText.includes('Нужно уточнить'));
  assert(marketText.some(text=>text.includes('1 / 2 · неизвестно 1')));
  assert(marketText.includes('Полная занятость'));
  assert(marketText.includes('на месте работодателя'));
  assert(marketText.some(text=>text.includes('Расхождение с предпочтением')&&text.includes('Удалённо')));
  assert.equal(elements.get('hh-search').disabled,true);
  state.hh_api_configured=true;
  vm.runInContext('fill(testState)',context);
  assert.equal(elements.get('hh-search').disabled,true);
  elements.get('hh-consent').checked=true;
  vm.runInContext('controls()',context);
  assert.equal(elements.get('hh-search').disabled,false);
  vm.runInContext('editVacancy(testState.vacancies[0])',context);
  assert.equal(elements.get('vacancy-title').readOnly,true);
  assert.equal(elements.get('vacancy-text').readOnly,false);
  assert.equal(elements.get('vacancy-text').value,state.vacancies[0].source_text);
  assert.equal(elements.get('cancel-vacancy-edit').hidden,false);
  vm.runInContext('resetVacancyEdit()',context);
  assert.equal(elements.get('vacancy-text').value,'');
  vm.runInContext('busy=true; controls()',context);
  assert.equal(elements.get('compare').disabled,true);
  vm.runInContext('busy=false; controls()',context);
  assert.equal(elements.get('compare').disabled,false);
  vm.runInContext('dirty=true; controls()',context);
  assert.equal(elements.get('analyze').disabled,true);
  state.ready_for_analysis=false;
  vm.runInContext('fill(testState)',context);
  assert.equal(elements.get('analyze').hidden,true);
  assert.equal(elements.get('external-consent').checked,false);
  vm.runInContext('fill(null)',context);
  assert.equal(elements.get('profile').hidden,true);
  console.log('UI behavior checks passed');
});
