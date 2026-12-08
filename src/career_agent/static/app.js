'use strict';
const $ = id => document.getElementById(id);
let token='', current=null, busy=false, dirty=false, vacancyButtons=[], editingVacancyId=null;
const fields=['role','seniority','location','remote','salary','constraints','salary-currency','salary-period','salary-tax','employment','contract','schedule','hours'];
function message(text,error=false){$('notice').textContent=text;$('notice').className=error?'error':'';}
async function api(path,body){const r=await fetch(path,{method:body?'POST':'GET',headers:{'X-Local-Token':token,...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{})});const result=await r.json();if(!r.ok)throw Error(result.error||'Ошибка запроса');return result;}
function controls(){ $('save').disabled=busy;$('approve').disabled=busy||dirty;$('analyze').disabled=busy||dirty||!current?.ready_for_analysis||!$('external-consent').checked;$('dirty-note').hidden=!dirty||!current;$('add-vacancy').disabled=busy||dirty||!current?.goal.approved_at;$('compare').disabled=busy||dirty||!current?.resume_analysis||!current?.vacancies?.length;for(const button of vacancyButtons)button.disabled=busy||dirty; }
function goal(){return {role:$('role').value.trim(),seniority:$('seniority').value.trim()||null,location:$('location').value.trim()||null,remote_preference:$('remote').value.trim()||null,salary_min:$('salary').value===''?null:Number($('salary').value),salary_currency:$('salary-currency').value||null,salary_period:$('salary-period').value||null,salary_tax_basis:$('salary-tax').value||null,employment_type:$('employment').value.trim()||null,contract_type:$('contract').value.trim()||null,schedule:$('schedule').value.trim()||null,working_hours:$('hours').value.trim()||null,constraints:$('constraints').value.split('\n').map(s=>s.trim()).filter(Boolean),approved_at:null};}
function fill(state){if(current?.case_id!==state?.case_id)resetVacancyEdit();current=state;dirty=false;const g=state?.goal||{};for(const [id,value] of Object.entries({role:g.role,seniority:g.seniority,location:g.location,remote:g.remote_preference,salary:g.salary_min,'salary-currency':g.salary_currency,'salary-period':g.salary_period,'salary-tax':g.salary_tax_basis,employment:g.employment_type,contract:g.contract_type,schedule:g.schedule,hours:g.working_hours,constraints:(g.constraints||[]).join('\n')}))$(id).value=value??'';
 $('external-consent').checked=false;
 $('form-title').textContent=state?'Карьерная цель':'Новый запрос';$('revision').textContent=state?'Версия '+state.revision:'';$('upload-area').hidden=!!state;$('consents').hidden=!!state;$('resume').required=!state;$('consent').required=!state;$('save').textContent=state?'Сохранить изменения':'Создать запрос';$('edit-hint').hidden=!state;$('details').hidden=!state;
 const ready=!!state?.ready_for_analysis;
 $('case-status').textContent=!state?'Начните с резюме':ready?'Цель подтверждена':state.status==='needs_review'?'Требуется проверка':state.missing_fields.length?'Нужны уточнения':'Подтвердите цель';
 $('status-description').textContent=!state?'Загрузите файл и укажите карьерные ожидания.':state.resume_analysis?'Профиль сохранён. Проверьте опыт, достижения и технологии.':ready?'Критерии сохранены. Можно запустить анализ резюме.':'Проверьте поля и сохраните изменения перед подтверждением.';
 $('analyze').hidden=!ready;$('external-consent-wrap').hidden=!ready;
 $('analysis-note').textContent=ready?'При запуске текст резюме передаётся внешней модели. Анализ может занять до двух минут.':'Подтвердите цель, чтобы запустить анализ резюме.';
 $('approve').hidden=!state||ready||state.missing_fields.length>0||state.status==='needs_review';
 const names={'resume_text':'Текст резюме','goal.role':'Основная роль','goal.seniority':'Желаемый уровень','goal.location':'География'};
 $('missing').replaceChildren();for(const f of state?.missing_fields||[]){const li=document.createElement('li');li.textContent='Укажите: '+(names[f]||f);$('missing').append(li);}
 $('resume-text').textContent=state?.resume_text||'';
 renderProfile(state);renderMarket(state);
 const data=state?{competencies:state.competencies,matches:state.matches,gaps:state.gaps,issues:state.issues}:{};
 const has=Object.values(data).some(a=>a?.length);$('results-description').textContent=has?'Данные и источники сохранены. Вакансии добавляются в отдельном блоке ниже.':'Сохранённых компетенций и рыночных результатов пока нет.';$('results').textContent=has?JSON.stringify(data,null,2):'';
 $('history').replaceChildren();for(const e of state?.events||[]){const li=document.createElement('li');li.textContent='Версия '+e.revision+' · '+new Date(e.occurred_at).toLocaleString('ru-RU');$('history').append(li);}controls();}
async function refreshList(){const cases=await api('/api/cases');$('cases').replaceChildren();for(const s of cases){const b=document.createElement('button');b.textContent=s.goal.role||'Запрос без цели';b.title=s.case_id;b.classList.toggle('selected',s.case_id===current?.case_id);b.onclick=()=>load(s.case_id);$('cases').append(b);}return cases;}
async function load(id){if(dirty&&!confirm('Перейти без сохранения изменений?'))return;try{fill(await api('/api/case?id='+encodeURIComponent(id)));await refreshList();message('');}catch(e){message(e.message,true);}}
for(const id of fields)$(id).addEventListener('input',()=>{dirty=true;controls();});
$('new-case').onclick=()=>{if(dirty&&!confirm('Создать новый запрос без сохранения изменений?'))return;fill(null);$('goal-form').reset();message('');refreshList().catch(e=>message(e.message,true));};
function encodedFile(file){return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(Error('Не удалось прочитать файл'));reader.readAsDataURL(file);});}
$('goal-form').onsubmit=async event=>{event.preventDefault();if(busy)return;busy=true;controls();try{let result;if(current){result=await api('/api/revise',{case_id:current.case_id,revision:current.revision,goal:goal()});}else{const file=$('resume').files[0];if(!file||file.size>10000000)throw Error('Выберите DOCX, TXT или MD размером до 10 МБ.');result=await api('/api/create',{goal:goal(),filename:file.name,file_base64:await encodedFile(file),consent:$('consent').checked,synthetic:$('synthetic').checked});}fill(await api('/api/case?id='+encodeURIComponent(result.case_id)));await refreshList();message('Запрос сохранён. Проверьте цель перед подтверждением.');}catch(e){message(e.message,true);}finally{busy=false;controls();}};
$('approve').onclick=async()=>{if(busy||dirty)return;if(!confirm('Подтвердить показанную карьерную цель, версия '+current.revision+'?'))return;busy=true;controls();try{const result=await api('/api/approve',{case_id:current.case_id,revision:current.revision,confirmed:true});fill(await api('/api/case?id='+encodeURIComponent(result.case_id)));await refreshList();message('Цель подтверждена. Анализ пока не запускается.');}catch(e){message(e.message,true);}finally{busy=false;controls();}};
window.addEventListener('beforeunload',event=>{if(dirty){event.preventDefault();event.returnValue='';}});
(async()=>{try{token=(await api('/api/session')).token;const cases=await refreshList();if(cases.length)await load(cases[0].case_id);else fill(null);}catch(e){message('Не удалось подключиться: '+e.message,true);}})();

$('external-consent').onchange=controls;
$('analyze').onclick=async()=>{if(busy||dirty||!current?.ready_for_analysis)return;if(!$('external-consent').checked)return;if(!confirm('Передать текст резюме внешней AI-модели через n8n?'))return;busy=true;controls();message('Анализируем резюме. Ожидайте результат…');try{const result=await api('/api/analyze',{case_id:current.case_id,revision:current.revision,consent_external_llm:true});fill(await api('/api/case?id='+encodeURIComponent(result.case_id)));await refreshList();message('Профиль сохранён. Проверьте опыт, навыки и вопросы для уточнения.');}catch(e){try{fill(await api('/api/case?id='+encodeURIComponent(current.case_id)));await refreshList();}catch{}message(e.message,true);}finally{busy=false;controls();}};

function addText(parent,tag,text){const el=document.createElement(tag);el.textContent=text;parent.append(el);return el;}
async function marketAction(path,fields={}){if(busy||dirty||!current)return;busy=true;controls();try{const result=await api(path,{case_id:current.case_id,revision:current.revision,...fields});fill(await api('/api/case?id='+encodeURIComponent(result.case_id)));await refreshList();message(path==='/api/compare'?'Сравнение сохранено. Проверьте неизвестные и неразобранные требования.':'Список вакансий сохранён.');return true;}catch(e){message(e.message,true);return false;}finally{busy=false;controls();}}
$('vacancy-form').onsubmit=async event=>{event.preventDefault();const path=editingVacancyId?'/api/vacancy/update':'/api/vacancy/add';const fields=editingVacancyId?{vacancy_id:editingVacancyId,text:$('vacancy-text').value}:{title:$('vacancy-title').value,url:$('vacancy-url').value,employer:$('vacancy-employer').value,text:$('vacancy-text').value};if(await marketAction(path,fields))resetVacancyEdit();};
function resetVacancyEdit(){editingVacancyId=null;for(const id of ['vacancy-title','vacancy-url','vacancy-employer','vacancy-text']){$(id).value='';$(id).readOnly=false;}$('add-vacancy').textContent='Добавить вакансию';$('vacancy-edit-hint').hidden=true;$('cancel-vacancy-edit').hidden=true;}
function editVacancy(vacancy){if(busy||dirty)return;editingVacancyId=vacancy.vacancy_id;for(const [id,value] of Object.entries({'vacancy-title':vacancy.title,'vacancy-url':vacancy.source_url,'vacancy-employer':vacancy.employer_name,'vacancy-text':vacancy.source_text})){$(id).value=value||'';$(id).readOnly=id!=='vacancy-text';}$('add-vacancy').textContent='Сохранить текст';$('vacancy-edit-hint').hidden=false;$('cancel-vacancy-edit').hidden=false;$('vacancy-form').scrollIntoView?.({behavior:'smooth'});}
$('cancel-vacancy-edit').onclick=()=>{if(!busy)resetVacancyEdit();};
$('compare').onclick=()=>marketAction('/api/compare');
function renderMarket(state){
 vacancyButtons=[];
 $('market').hidden=!state?.goal.approved_at;const root=$('market-results');root.replaceChildren();if(!state)return;
 const vacancies=state.vacancies||[];const summary=state.market_summary;
 if(!vacancies.length){addText(root,'p','Добавленных вакансий пока нет.');return;}
 if(summary){addText(root,'h3','Выборка: '+summary.unique_vacancies+' вакансий · '+summary.known_unique_employers+' работодателей');const limits=addText(root,'ul','');for(const text of summary.limitations)addText(limits,'li',text);}
 const coverage=c=>c.denominator?c.numerator+' / '+c.denominator+' · неизвестно '+c.unknown_count:'Нет извлечённых требований';
 const statuses={full:'Упомянуто в резюме',unknown:'Нужно уточнить',missing:'Отсутствие подтверждено',partial:'Частично'};
 for(const vacancy of vacancies){const card=addText(root,'section','');card.className='vacancy-card';addText(card,'h3',vacancy.title||vacancy.vacancy_id);addText(card,'p',vacancy.employer_name||'Работодатель не указан');
  if(/^https?:\/\//i.test(vacancy.source_url||'')){const link=addText(card,'a','Открыть источник');link.href=vacancy.source_url;link.target='_blank';link.rel='noopener noreferrer';}
  for(const warning of vacancy.extraction_warnings||[])addText(card,'p',warning);
  const comparison=(state.comparisons||[]).find(c=>c.vacancy_id===vacancy.vacancy_id);
  renderConditions(card,vacancy,comparison);
  if(comparison)addText(card,'p','Покрытие технологий: '+coverage(comparison.all_requirements)+'. Обязательные: '+coverage(comparison.must_have)+'.');
  const scroll=addText(card,'div','');scroll.className='table-scroll';const table=addText(scroll,'table','');const header=addText(table,'tr','');for(const text of ['Технология','Требование','По резюме'])addText(header,'th',text);
  for(const requirement of vacancy.requirements){const row=addText(table,'tr','');const match=(state.matches||[]).find(m=>m.vacancy_id===vacancy.vacancy_id&&m.skill_id===requirement.skill_id);addText(row,'td',requirement.label||requirement.skill_id);addText(row,'td',requirement.must_have?'Обязательно':'Будет плюсом');addText(row,'td',match?statuses[match.status]:'Сравнение не запущено');}
  const source=addText(card,'details','');addText(source,'summary','Исходный текст и извлечённые требования');addText(source,'pre',vacancy.source_text);for(const r of vacancy.requirements)addText(source,'p',(r.label||r.skill_id)+': '+r.source_text);
  const edit=addText(card,'button','Дополнить текст');vacancyButtons.push(edit);edit.type='button';edit.disabled=busy||dirty;edit.onclick=()=>editVacancy(vacancy);
  const remove=addText(card,'button','Удалить вакансию');vacancyButtons.push(remove);remove.type='button';remove.disabled=busy||dirty;remove.onclick=()=>{if(confirm('Удалить эту вакансию и сбросить текущее сравнение?'))marketAction('/api/vacancy/remove',{vacancy_id:vacancy.vacancy_id});};
 }
 if(state.comparisons?.length){addText(root,'h3','Что уточнить по технологиям');if(!state.gaps.length)addText(root,'p','Все извлечённые технологии упомянуты в резюме. Проверьте также неразобранные требования и глубину опыта.');for(const gap of state.gaps){const label=vacancies.flatMap(v=>v.requirements).find(r=>r.skill_id===gap.skill_id)?.label||gap.skill_id;addText(root,'p',label+': '+(gap.types.includes('missing_skill')?'отсутствие подтверждено.':'недостаточно данных об опыте; отсутствие навыка не установлено.'));}}
 if(summary?.skill_demand.length){const demand=addText(root,'details','');addText(demand,'summary','Частоты технологий в добавленной выборке');for(const skill of summary.skill_demand)addText(demand,'p',skill.skill_id+': '+skill.vacancy_count+' вакансий · '+skill.employer_count+' известных работодателей');}
}
function renderConditions(parent,vacancy,comparison){
 const labels={income:'Уровень дохода',experience:'Опыт работы',employment_type:'Тип занятости',contract_type:'Оформление',schedule:'График',working_hours:'Рабочие часы',work_format:'Формат работы',location:'Место работы'};
 const statuses={compatible:'Соответствует предпочтению',conflict:'Расхождение с предпочтением',unknown:'Нужно уточнить',no_preference:'Предпочтение не задано'};
 addText(parent,'h4','Условия вакансии');const scroll=addText(parent,'div','');scroll.className='table-scroll';const table=addText(scroll,'table','');const header=addText(table,'tr','');for(const text of ['Характеристика','В вакансии','Сопоставление'])addText(header,'th',text);
 for(const [field,label] of Object.entries(labels)){const fact=vacancy.conditions?.[field];const check=comparison?.condition_checks?.find(c=>c.field===field);const row=addText(table,'tr','');addText(row,'th',label);addText(row,'td',fact?.status==='conflicting'?'Противоречащие значения':fact?.value||'Не указано');const result=addText(row,'td',check?statuses[check.status]+'. '+(check.candidate_value?'Ваш критерий: '+check.candidate_value+'. ':'')+check.explanation:'Сравнение не запущено');if(check?.status==='conflict')result.className='condition-conflict';}
 const sources=addText(parent,'details','');addText(sources,'summary','Источники характеристик');for(const [field,label] of Object.entries(labels)){const fact=vacancy.conditions?.[field];if(fact?.evidence?.length){addText(sources,'h4',label);for(const evidence of fact.evidence)addText(sources,'blockquote',evidence.quote_or_span);}}
}
function renderProfile(state){
 const root=$('profile');root.replaceChildren();const p=state?.resume_analysis;root.hidden=!p;if(!p)return;
 addText(root,'h2','Профиль из резюме');addText(root,'p','Черновик профиля. Проверьте результаты по исходному резюме.');
 if(p.validation_warnings?.length){addText(root,'h3','Часть ответа требует уточнения');const warnings=addText(root,'ul','');for(const warning of p.validation_warnings)addText(warnings,'li',warning);}
 if(!p.normalization_version)addText(root,'p','Ранее сохранённый результат: для проверки цитат и нормализации запустите анализ повторно.');
 addText(root,'h3','Краткое описание · черновик AI');addText(root,'p',p.summary);addText(root,'h3','Опыт и достижения');
 for(const item of p.experience){addText(root,'h4',[item.role,item.organization,item.period].filter(Boolean).join(' · '));
  if(item.achievements?.length){const list=addText(root,'ul','');for(const achievement of item.achievements)addText(list,'li',achievement.text);}
  else addText(root,'blockquote',item.source_text||item.evidence_quote);
 }
 if(p.experience_source_text){const source=addText(root,p.experience_extraction_version?'details':'section','');addText(source,p.experience_extraction_version?'summary':'h4','Полный исходный раздел опыта');addText(source,'pre',p.experience_source_text);}
 else addText(root,'p','Полный раздел опыта не распознан. Проверьте текст загруженного резюме; показанные цитаты могут охватывать не весь опыт.');
 if(p.projects.length)addText(root,'h3','Проекты');for(const item of p.projects){addText(root,'h4',item.name||'Проект');addText(root,'p',item.description);addText(root,'blockquote',item.evidence_quote);}
 if(p.skills.length){addText(root,'h3','Инструменты и технологии');const list=addText(root,'ul','');list.className='skill-tags';const seen=new Set();for(const skill of p.skills){const key=(skill.skill_id||skill.label).toLocaleLowerCase();if(!seen.has(key)){seen.add(key);addText(list,'li',skill.label);}}}
 if(p.languages?.length){addText(root,'h3','Языки');const list=addText(root,'ul','');for(const language of p.languages)addText(list,'li',language.label+(language.proficiency?' · '+language.proficiency+' (по резюме)':''));}
 if(p.uncertainties.length)addText(root,'h3','Что уточнить');for(const item of p.uncertainties){addText(root,'h4',item.question);addText(root,'p',item.reason);}
 addText(root,'p','Источник: резюме, версия кейса '+p.source_revision+'. Рыночная выборка пока не собрана.');
}
