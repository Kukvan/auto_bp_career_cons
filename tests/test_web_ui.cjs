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
vm.runInContext(fs.readFileSync(path.join(root,'vacancy-ui.js'),'utf8'),context);
vm.runInContext(fs.readFileSync(path.join(root,'app.js'),'utf8'),context);
setImmediate(async()=>{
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
  assert.equal(elements.get('panel-resume').hidden,false);
  assert.equal(elements.get('panel-vacancies').hidden,true);
  elements.get('tab-vacancies').onclick();
  assert.equal(elements.get('panel-resume').hidden,true);
  assert.equal(elements.get('panel-vacancies').hidden,false);
  elements.get('tab-comparison').onclick();
  assert.equal(elements.get('panel-vacancies').hidden,true);
  assert.equal(elements.get('panel-comparison').hidden,false);
  elements.get('tab-resume').onclick();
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
  const marketText=allText(elements.get('comparison-results'));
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
  state.goal.approved_at='2026-12-01';
  state.vacancies=[{vacancy_id:'hh-123',title:'RSS NLP',source_url:'https://hh.ru/vacancy/123',
    import_method:'hh_rss',source_text:'Brief only',requirements:[],extraction_warnings:[]}];
  state.comparisons=[];state.matches=[];state.gaps=[];
  vm.runInContext('fill(testState)',context);
  assert.equal(elements.get('compare').disabled,true);
  assert.equal(elements.get('rss-search').disabled,true);
  elements.get('rss-consent').checked=true;
  vm.runInContext('controls()',context);
  assert.equal(elements.get('rss-search').disabled,false);
  assert(allText(elements.get('market-results')).includes('Добавить описание'));
  // A large collection renders one page and descriptions only when opened.
  state.vacancies=Array.from({length:1000},(_,index)=>({vacancy_id:'page-'+index,
    title:'Role '+index,employer_name:'Employer '+index,import_method:'manual',
    source_url:'https://example.invalid/'+index,source_text:'Обязанности:\nRecall@5 89%; MRR 94%.\nТребования:\nPython',
    requirements:[],extraction_warnings:[],conditions:{income:{status:'stated',value:'200000 RUB'}}}));
  vm.runInContext('fill(testState)',context);
  const grid=()=>elements.get('market-results').children.find(child=>child.className==='vacancy-grid');
  assert.equal(grid().children.length,10);
  assert(allText(grid()).includes('Role 0'));
  assert(!allText(grid()).includes('Role 10'));
  assert(allText(elements.get('market-results')).includes('1–10 из 1000'));
  const first=grid().children[0];
  const actions=first.children[0].children[1];
  assert(actions.children.some(child=>child.textContent==='Удалить'));
  const description=first.children.find(child=>child.className==='vacancy-description');
  assert.equal(description.children[1].children.length,0);
  description.open=true;description.ontoggle();
  assert(allText(description).includes('Recall@5 89%; MRR 94%.'));
  assert(allText(description).includes('Требования'));
  vm.runInContext('vacancyPage=100; renderMarket(testState)',context);
  assert.equal(grid().children.length,10);
  assert(allText(grid()).includes('Role 999'));
  elements.get('vacancy-filter').value='Role 999';elements.get('vacancy-filter').oninput();
  assert.equal(grid().children.length,1);
  assert(allText(grid()).includes('Role 999'));
  elements.get('vacancy-filter').value='';elements.get('vacancy-filter').oninput();
  elements.get('vacancy-source').value='rss';elements.get('vacancy-source').onchange();
  assert.equal(elements.get('source-rss').hidden,false);
  assert.equal(elements.get('source-trud').hidden,true);
  assert.equal(elements.get('source-hh').hidden,true);
  elements.get('open-manual').onclick();
  assert.equal(elements.get('manual-dialog').hidden,false);
  elements.get('vacancy-work_format').value='Удалённо';
  elements.get('vacancy-working_hours').value='8';
  elements.get('vacancy-schedule').value='5/2';
  elements.get('vacancy-text').value='Обязанности:\nRAG latency 1–2 секунды\nТребования:\nPython';
  const compiled=vm.runInContext('manualText()',context);
  assert(compiled.includes('Формат работы: Удалённо'));
  assert(compiled.includes('Рабочие часы: 8'));
  assert(compiled.includes('График: 5/2'));
  assert(compiled.includes('RAG latency 1–2 секунды'));
  state.vacancy_analysis_configured=true;
  vm.runInContext('fill(testState)',context);
  vm.runInContext('vacancyAnalysisButtons[0].checkbox.checked=true;vacancyAnalysisButtons[0].checkbox.onchange()',context);
  assert.equal(vm.runInContext('vacancyAnalysisButtons[0].button.disabled',context),false);
  vm.runInContext("vacancyAnalysisStates.set(vacancyAnalysisButtons[0].key,{status:'running',started:Date.now()});busy=true;controls()",context);
  assert.equal(vm.runInContext('vacancyAnalysisButtons[0].button.textContent',context),'Анализируется…');
  assert(vm.runInContext('vacancyAnalysisButtons[0].button.className',context).includes('ai-running'));
  vm.runInContext("vacancyAnalysisStates.set(vacancyAnalysisButtons[0].key,{status:'error',message:'HTTP 500'});busy=false;controls()",context);
  assert.equal(vm.runInContext('vacancyAnalysisButtons[0].status.textContent',context),'HTTP 500');
  assert.equal(vm.runInContext('vacancyAnalysisButtons[0].button.textContent',context),'Повторить анализ');
  elements.get('close-manual').onclick();
  assert.equal(elements.get('manual-dialog').hidden,true);
  context.qualityRoot=new Element();
  context.qualityVacancy={vacancy_id:'quality-example',understanding:{claims:[{kind:'requirement',text:'Python 3.10+',quote:'Python 3.10+'}]},
    experience_comparison:{quality_version:'comparison-quality-1',content_reviewed:false,assessments:[{
      claim_index:0,status:'full',explanation:'Есть Python, версия не указана.',resume_quotes:['Python'],
      quality_flags:['Версия Python 3.10+ не подтверждена.'],review_reasons:[]}]}};
  vm.runInContext('renderExperienceComparison(qualityRoot,qualityVacancy)',context);
  assert(allText(context.qualityRoot).includes('Требует проверки · 1'));
  assert(!allText(context.qualityRoot).includes('Подтверждается · 1'));
  assert(allText(context.qualityRoot).includes('Версия Python 3.10+ не подтверждена.'));
  state.assessment_feedback=[{vacancy_id:'quality-example',claim_index:0,issue_id:'candidate-objection',reason:'Проверьте мой опыт.'}];
  context.qualityVacancy.experience_comparison.assessments[0].quality_flags=[];
  context.qualityRoot=new Element();
  vm.runInContext('renderExperienceComparison(qualityRoot,qualityVacancy)',context);
  assert(allText(context.qualityRoot).includes('Требует проверки · 1'));
  assert(allText(context.qualityRoot).includes('Ваше замечание: Проверьте мой опыт.'));
  assert(allText(context.qualityRoot).includes('Отозвать замечание'));
  state.vacancy_ranking=[{vacancy_id:state.vacancies[0].vacancy_id,score:40,total:2,full:1,partial:0,unknown:1,review:0,must_full:0,must_total:1,conflicts:['income'],unknown_conditions:['work_format'],evidence:[]}];
  vm.runInContext('renderRanking(testState)',context);
  assert(allText(elements.get('ranking-results')).includes('40'));
  assert(allText(elements.get('ranking-results')).includes('Конфликты условий: доход'));
  assert(allText(elements.get('ranking-results')).includes('Уточнить условия: формат работы'));
  const rankingBase=state.vacancy_ranking[0];
  state.vacancy_ranking=[rankingBase,
    {...rankingBase,vacancy_id:state.vacancies[1].vacancy_id,score:null},
    {...rankingBase,vacancy_id:state.vacancies[2].vacancy_id,score:0},
    {...rankingBase,vacancy_id:state.vacancies[3].vacancy_id,score:90},
    {...rankingBase,vacancy_id:state.vacancies[4].vacancy_id,score:75,status:'stale'}];
  vm.runInContext('renderRanking(testState)',context);
  assert.equal(vm.runInContext('rankedRows(testState).length',context),3);
  assert(vm.runInContext('rankedRows(testState).some(r=>r.score===0)',context));
  vm.runInContext("rankingSort='score';rankingDirection=-1",context);
  assert.deepEqual(Array.from(vm.runInContext('rankedRows(testState).map(r=>r.score)',context)),[90,40,0]);
  vm.runInContext("rankingDirection=1;rankingFilter='all'",context);
  assert.deepEqual(Array.from(vm.runInContext('rankedRows(testState).slice(0,3).map(r=>r.score)',context)),[0,40,90]);
  vm.runInContext("rankingFilter='unrated'",context);
  assert.equal(vm.runInContext('rankedRows(testState).length',context),2);
  vm.runInContext("rankingFilter='rated';rankingSort='recommended'",context);
  context.targetId=state.vacancies[999].vacancy_id;
  vm.runInContext("setView('ranking');openVacancyCard(targetId)",context);
  assert.equal(elements.get('panel-ranking').hidden,true);
  assert.equal(elements.get('panel-vacancies').hidden,false);
  assert.equal(vm.runInContext('vacancyPage',context),100);
  assert(allText(grid()).includes('Role 999'));
  // Simulate persisted server state: a normal run reuses saved results, force updates both.
  const saved=JSON.parse(JSON.stringify(state));saved.vacancies=[saved.vacancies[0]];
  saved.goal.approved_at='2026-12-10';saved.experience_matching_configured=true;
  saved.vacancies[0].understanding={claims:[{kind:'task',text:'Task',quote:'Task',importance:'unclear'}],questions:[]};
  saved.vacancies[0].experience_comparison={assessments:[]};
  saved.vacancy_ranking=[];const calls=[];
  context.fetch=async (url,options)=>{
    if(options?.method==='POST'){
      calls.push(url);saved.revision++;
      assert.equal(url,'/api/ranking/start');
      const request=JSON.parse(options.body);assert.equal(request.consent_resume_matching,true);
      saved.ranking_job={job_id:'job',status:'completed',completed:1,total:1};
      return {ok:true,json:async()=>({case_id:saved.case_id})};
    }
    return {ok:true,json:async()=>url.startsWith('/api/case?')?saved:[]};
  };
  context.saved=saved;vm.runInContext("fill(saved);setView('ranking')",context);
  elements.get('ranking-consent').checked=true;
  await vm.runInContext('runRanking()',context);
  assert.deepEqual(calls,['/api/ranking/start']);
  assert(allText(grid()).includes('Результат AI-анализа · сохранён'));
  elements.get('ranking-force').checked=true;elements.get('ranking-consent').checked=true;
  await vm.runInContext('runRanking()',context);
  assert.deepEqual(calls,['/api/ranking/start','/api/ranking/start']);
  assert.equal(elements.get('panel-ranking').hidden,false);
  vm.runInContext('vacancyAnalysisStates.clear();fill(saved)',context);
  assert(allText(grid()).includes('Результат AI-анализа · сохранён'));
  saved.ranking_job={job_id:'job',status:'running',completed:1,total:3,current_vacancy:saved.vacancies[0].vacancy_id,step:'compare'};
  vm.runInContext('fill(saved)',context);
  assert.equal(vm.runInContext('rankingRunning',context),true);
  assert(elements.get('ranking-progress').textContent.includes('1 / 3'));
  assert.equal(elements.get('rank-stop').hidden,false);
  saved.ranking_job.status='failed';saved.ranking_job.error='Проверьте n8n';
  vm.runInContext('fill(saved)',context);
  assert.equal(vm.runInContext('rankingRunning',context),false);
  assert(elements.get('ranking-progress').textContent.includes('Проверьте n8n'));
  assert.equal(elements.get('rank-retry').hidden,false);
  saved.ranking_job.attempt=3;
  vm.runInContext('fill(saved)',context);
  assert.equal(elements.get('rank-retry').disabled,true);
  vm.runInContext('fill(null)',context);
  assert.equal(elements.get('profile').hidden,true);
  console.log('UI behavior checks passed');
});
