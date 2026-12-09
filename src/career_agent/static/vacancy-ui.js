'use strict';
let vacancyPage=1, comparisonPage=1, vacancyPageSize=10;
let paginationControls=[];
let vacancyAnalysisButtons=[];
const vacancyAnalysisStates=new Map(),vacancyAnalysisConsents=new Set();
function analysisKey(vacancy){return (current?.case_id||'')+':'+vacancy.vacancy_id;}
function showVacancyAIStatus(state){$('vacancy-ai-status').hidden=false;$('vacancy-ai-status').textContent=state?.vacancy_analysis_configured?'AI-анализ подключён. Запускайте его в нужной карточке — согласие, ход анализа и результат находятся рядом.':'AI-анализ вакансий пока не подключён.';}
function updateVacancyAnalysisControls(){for(const item of vacancyAnalysisButtons){
 const progress=vacancyAnalysisStates.get(item.key);const running=progress?.status==='running';
 item.checkbox.checked=vacancyAnalysisConsents.has(item.key);item.checkbox.disabled=busy||dirty||!item.available;
 item.button.disabled=busy||dirty||!item.available||!item.checkbox.checked;
 item.button.textContent=running?(item.operation==='compare'?'Сопоставляется…':'Анализируется…'):progress?.status==='error'?(item.operation==='compare'?'Повторить сопоставление':'Повторить анализ'):item.operation==='compare'?(item.hasResult?'Повторить сопоставление':'Сопоставить с моим опытом'):item.hasResult?'Повторить AI-анализ':'AI-анализ вакансии';
 item.button.className='primary'+(running?' ai-running':'');item.button.setAttribute?.('aria-busy',String(running));
 item.status.className='vacancy-analysis-status '+(progress?.status|| (item.hasResult?'done':''));
 item.status.textContent=running?'Модель обрабатывает вакансию · '+Math.floor((Date.now()-progress.started)/1000)+' с. Ожидание ограничено 120 секундами.':progress?.message|| (item.hasResult?'Готово. AI-разбор сохранён в этой карточке.':!item.available?'Для анализа нужны подключённая модель и полное описание.':'Отметьте согласие в этой карточке и запустите анализ.');
}}
async function analyzeVacancy(vacancy,operation='analyze'){
 const key=analysisKey(vacancy)+(operation==='compare'?':compare':'');if(busy||dirty||!current||!vacancyAnalysisConsents.has(key))return;
 const caseId=current.case_id,revision=current.revision;
 vacancyAnalysisStates.set(key,{status:'running',started:Date.now()});busy=true;controls();
 const timer=setInterval(updateVacancyAnalysisControls,1000);
 try{const result=await api(operation==='compare'?'/api/vacancy/compare-experience':'/api/vacancy/analyze',{case_id:caseId,revision,vacancy_id:vacancy.vacancy_id,consent_external_llm:true,consent_resume_matching:operation==='compare'});
  vacancyAnalysisStates.set(key,{status:'done',message:operation==='compare'?'Готово. Сопоставление сохранено и открыто ниже. Проверьте основания в резюме.':'Готово. Разбор сохранён и открыт ниже. Проверьте выводы и цитаты.'});
  fill(await api('/api/case?id='+encodeURIComponent(result.case_id)));
 }catch(e){vacancyAnalysisStates.set(key,{status:'error',message:e.message});try{fill(await api('/api/case?id='+encodeURIComponent(caseId)));}catch{renderMarket(current);}}
 finally{clearInterval(timer);busy=false;vacancyAnalysisConsents.delete(key);controls();}
}
function renderUnderstanding(parent,analysis){
 if(!analysis)return;
 const section=addText(parent,'section','');section.className='ai-understanding';
 addText(section,'h4','AI-разбор содержания · черновик');
 addText(section,'p','Цитаты проверены по исходному тексту. Интерпретация и обязательность требуют проверки; текущий расчёт соответствия использует прежние правила.').className='hint';
 const labels={task:'Задачи',requirement:'Требования',condition:'Условия'};
 const importance={must:'Обязательные требования',nice:'Будет плюсом',unclear:'Обязательность нужно уточнить'};
 const uniqueText=claims=>[...new Map(claims.map(c=>[c.text.trim().toLocaleLowerCase().replace(/\s+/g,' '),c])).values()];
 const renderList=claims=>{const list=addText(section,'ul','');for(const claim of uniqueText(claims))addText(list,'li',claim.text);};
 for(const [kind,label] of Object.entries(labels)){
  const claims=analysis.claims.filter(c=>c.kind===kind);if(!claims.length)continue;
  addText(section,'h4',label);
  if(kind==='requirement'){for(const [level,title] of Object.entries(importance)){const group=claims.filter(c=>c.importance===level);if(group.length){addText(section,'h5',title);renderList(group);}}}
  else renderList(claims);
 }
 if(analysis.questions.length){const questions=addText(section,'details','');addText(questions,'summary','Вопросы для уточнения ('+analysis.questions.length+')');const list=addText(questions,'ul','');for(const question of [...new Set(analysis.questions)])addText(list,'li',question);}
 const quotes=[...new Set(analysis.claims.map(c=>c.quote))];
 const evidence=addText(section,'details','');addText(evidence,'summary','Источники: цитаты из вакансии ('+quotes.length+')');
 for(const quote of quotes)addText(evidence,'blockquote',quote);
}
function renderExperienceComparison(parent,vacancy){
 const comparison=vacancy.experience_comparison;if(!comparison)return;
 addText(parent,'h4','Соответствие задачам и требованиям');
 addText(parent,'p','Нажмите на пункт, чтобы увидеть обоснование. Оценки — черновик по тексту резюме.').className='hint';
 addText(parent,'p',comparison.quality_version?(comparison.content_reviewed?'Выполнены проверка правилами и независимый просмотр моделью. Это не заменяет проверку профессиональных компетенций.':'Проверка правилами выполнена. Независимый просмотр моделью ещё не выполнен.'):'Этот результат ещё не проверен правилами качества.').className='hint';
 if(!comparison.quality_version){const check=listButton(parent,'Проверить оценки правилами',()=>marketAction('/api/vacancy/review-experience',{vacancy_id:vacancy.vacancy_id}));vacancyButtons.push(check);}
 const bucket=row=>(row.quality_flags?.length||row.review_reasons?.length)?'review':row.status;
 const labels={review:'Требует проверки',full:'Подтверждается',partial:'Частично',unknown:'Не удалось подтвердить'};
 const toolbar=addText(parent,'div','');toolbar.className='experience-toolbar';
 const filterLabel=addText(toolbar,'label','Показать');
 const filter=addText(filterLabel,'select','');filter.setAttribute?.('aria-label','Фильтр результатов сопоставления');
 for(const [value,title] of [['all','Все пункты ('+comparison.assessments.length+')'],...Object.entries(labels).map(([key,title])=>[key,title+' ('+comparison.assessments.filter(row=>bucket(row)===key).length+')'])]){const option=addText(filter,'option',title);option.value=value;}
 const groups=[],expanders=[];
 const expand=listButton(toolbar,'Раскрыть обоснования',()=>{for(const item of expanders)item.open=true;});
 listButton(toolbar,'Свернуть',()=>{for(const item of expanders)item.open=false;});
 expand.title='Раскрыть объяснения без дополнительных вызовов модели';
 filter.onchange=()=>{for(const group of groups)group.element.hidden=filter.value!=='all'&&filter.value!==group.status;};
 for(const [status,label] of Object.entries(labels)){
  const rows=comparison.assessments.filter(row=>bucket(row)===status);if(!rows.length)continue;
  const group=addText(parent,'section','');group.className='experience-group '+status;groups.push({element:group,status});
  addText(group,'h4',label+' · '+rows.length);
  for(const row of rows){const claim=vacancy.understanding.claims[row.claim_index];
   const section=addText(group,'details','');section.className='experience-assessment';expanders.push(section);
   const summary=addText(section,'summary','');addText(summary,'span',claim.kind==='task'?'Задача: ':'Требование: ').className='assessment-kind';
   addText(summary,'span',claim.text).className='assessment-title';
   const body=addText(section,'div','');body.className='assessment-body';
   if(status==='review'){
    addText(body,'p','Исходная оценка модели: '+labels[row.status]+'. Она требует проверки.');
    if(row.quality_flags?.length){addText(body,'h5','Замечания правил');const list=addText(body,'ul','');for(const issue of row.quality_flags)addText(list,'li',issue);}
    if(row.review_reasons?.length){addText(body,'h5','Замечания независимой AI-проверки');const list=addText(body,'ul','');for(const issue of row.review_reasons)addText(list,'li',issue);}
   }
   addText(body,'p',row.explanation);
   const evidence=addText(body,'details','');addText(evidence,'summary','Показать цитаты');
   addText(evidence,'h5','Вакансия');addText(evidence,'blockquote',claim.quote);
   if(row.resume_quotes.length){addText(evidence,'h5','Резюме');for(const quote of [...new Set(row.resume_quotes)])addText(evidence,'blockquote',quote);}
   else addText(evidence,'p','Подтверждающей цитаты в резюме нет. Это не означает отсутствия навыка.');
  }
 }
}
function renderExperiencePanel(card,vacancy){
 if(!vacancy.understanding)return;
 const panel=addText(card,'section','');panel.className='vacancy-ai-panel';
 addText(panel,'h4','Сопоставление с вашим опытом');
 const key=analysisKey(vacancy)+':compare';const label=addText(panel,'label','');label.className='check';
 const checkbox=addText(label,'input','');checkbox.type='checkbox';
 addText(label,'span','Разрешаю отправить текст резюме и этой вакансии AI-модели для сопоставления опыта.');
 checkbox.onchange=()=>{if(checkbox.checked)vacancyAnalysisConsents.add(key);else vacancyAnalysisConsents.delete(key);controls();};
 const button=listButton(panel,'Сопоставить с моим опытом',()=>analyzeVacancy(vacancy,'compare'));button.className='primary';
 const status=addText(panel,'p','');status.setAttribute?.('role','status');
 vacancyAnalysisButtons.push({key,checkbox,button,status,operation:'compare',hasResult:!!vacancy.experience_comparison,
  available:!!current?.experience_matching_configured&&!!current?.resume_analysis&&vacancy.understanding.claims.some(c=>c.kind==='task'||c.kind==='requirement')});
 if(!current?.resume_analysis)addText(panel,'p','Сначала проанализируйте резюме на вкладке «Резюме и цель».').className='hint';
 if(vacancy.experience_comparison){const result=addText(panel,'details','');addText(result,'summary','Результат сопоставления с опытом');const body=addText(result,'div','');let rendered=false;
  const populate=()=>{if(result.open&&!rendered){rendered=true;renderExperienceComparison(body,vacancy);}};result.ontoggle=populate;
  if(vacancyAnalysisStates.get(key)?.status==='done'){result.open=true;populate();}
 }
}
function updatePaginationControls(){for(const item of paginationControls)item.element.disabled=busy||item.atBoundary;}
const manualConditionFields={income:'Уровень дохода',location:'Город',experience:'Опыт работы',work_format:'Формат работы',employment_type:'Тип занятости',contract_type:'Оформление',schedule:'График',working_hours:'Рабочие часы'};

function selectVacancySource(){
 const selected=$('vacancy-source').value||'trud';
 for(const name of ['trud','rss','hh'])$('source-'+name).hidden=name!==selected;
}
function resetVacancyNavigation(){vacancyPage=1;comparisonPage=1;$('vacancy-filter').value='';$('vacancy-completeness').value='all';}
function initVacancyUI(){
 $('vacancy-ai-consent').onchange=controls;
 $('manual-title').textContent='Добавить вакансию';$('close-manual').textContent='×';$('close-manual').setAttribute?.('aria-label','Закрыть форму');
 $('vacancy-source').onchange=selectVacancySource;selectVacancySource();
 $('open-manual').onclick=()=>{resetVacancyEdit();openManualDialog();};
 $('close-manual').onclick=closeManualDialog;
 $('manual-dialog').addEventListener('cancel',event=>{if(busy)event.preventDefault();});
 const error=addText($('vacancy-form'),'p','');error.id='manual-error';error.setAttribute?.('role','alert');error.className='manual-error';
 $('vacancy-filter').oninput=()=>{vacancyPage=1;renderMarket(current);controls();};
 $('vacancy-completeness').onchange=()=>{vacancyPage=1;renderMarket(current);controls();};
 $('vacancy-page-size').onchange=()=>{vacancyPageSize=Number($('vacancy-page-size').value)||10;vacancyPage=1;comparisonPage=1;renderMarket(current);controls();};
}
function openManualDialog(){
 $('manual-title').textContent=editingVacancyId?'Редактирование вакансии':'Добавить вакансию';
 const dialog=$('manual-dialog');dialog.hidden=false;
 if(dialog.showModal&&!dialog.open)dialog.showModal();
 $('vacancy-title').focus?.();
}
function closeManualDialog(){if(busy)return;$('manual-dialog').close?.();$('manual-dialog').hidden=true;}
function manualText(){
 const body=$('vacancy-text').value.trim();
 if(!body)throw Error('Добавьте описание вакансии: обязанности, требования и условия.');
 const rows=Object.entries(manualConditionFields).map(([field,label])=>{
  const value=$('vacancy-'+field).value.trim();
  if(/[\r\n]/.test(value))throw Error('Условия работы заполняются одной строкой.');
  return value?label+': '+value:'';
 }).filter(Boolean);
 return (rows.length?'Условия вакансии:\n'+rows.join('\n')+'\n\n':'')+body;
}
function fillManualConditions(vacancy){
 let body=vacancy.source_text||'';
 for(const field of Object.keys(manualConditionFields)){
  const fact=vacancy.conditions?.[field];
  $('vacancy-'+field).value=fact?.status==='stated'?fact.value||'':'';
  // Exact metadata evidence is moved to editable fields; other source text is retained.
  if(fact?.status==='stated')for(const proof of fact.evidence||[]){
   if(proof.quote_or_span)body=body.replace(proof.quote_or_span,'');
  }
 }
 body=body.replace(/^Условия вакансии:\s*\n/,'').trim();
 $('vacancy-text').value=body;
}
function resetManualConditions(){for(const field of Object.keys(manualConditionFields))$('vacancy-'+field).value='';}
function vacancySections(text){
 const result=[];let title='Описание',lines=[];
 const headers=/^(обязанности|задачи|требования|обязательные требования|требования к кандидату|требования к знаниям|требования к навыкам, умениям|используемые инструменты(?: \(оборудование\))?|данные по вакансии|будет плюсом|условия|мы предлагаем|responsibilities|requirements|nice to have|benefits)\s*:?\s*(.*)$/i;
 for(const line of (text||'').split('\n')){
  const match=line.trim().match(headers);
  if(match){if(lines.join('\n').trim())result.push({title,text:lines.join('\n').trim()});title=match[1];title=title[0].toLocaleUpperCase()+title.slice(1);lines=match[2]?[match[2]]:[];}
  else lines.push(line);
 }
 if(lines.join('\n').trim())result.push({title,text:lines.join('\n').trim()});
 return result;
}
function sourceName(vacancy){return {trudvsem_api:'Работа России',hh_api:'HH',hh_rss:'HH · краткая карточка',hh_rss_manual:'HH · описание добавлено',manual:'Добавлена вручную'}[vacancy.import_method]||'Вакансия';}
function factValue(vacancy,field){const fact=vacancy.conditions?.[field];return fact?.status==='stated'?fact.value:null;}
function listButton(parent,label,onclick){const button=addText(parent,'button',label);button.type='button';button.onclick=onclick;return button;}
function pagination(parent,total,comparisonMode){
 const size=vacancyPageSize,pages=Math.max(1,Math.ceil(total/size));
 let page=Math.min(Math.max(1,comparisonMode?comparisonPage:vacancyPage),pages);
 if(comparisonMode)comparisonPage=page;else vacancyPage=page;
 const bar=addText(parent,'div','');bar.className='pagination';bar.setAttribute?.('aria-label','Страницы вакансий');
 addText(bar,'span',total?((page-1)*size+1)+'–'+Math.min(page*size,total)+' из '+total:'0 вакансий');
 const move=value=>{if(busy)return;if(comparisonMode)comparisonPage=value;else vacancyPage=value;renderMarket(current);controls();$('panel-'+(comparisonMode?'comparison':'vacancies')).scrollIntoView?.({behavior:'smooth',block:'start'});};
 const previous=listButton(bar,'← Назад',()=>move(page-1));paginationControls.push({element:previous,atBoundary:page<=1});previous.disabled=page<=1||busy;
 const label=addText(bar,'label','Страница');label.className='page-jump';
 const input=addText(label,'input','');input.type='number';input.min='1';input.max=String(pages);input.value=String(page);input.setAttribute?.('aria-label','Номер страницы');
 paginationControls.push({element:input,atBoundary:false});input.disabled=busy;
 input.onchange=()=>{const value=Number(input.value);if(Number.isInteger(value)&&value>=1&&value<=pages)move(value);else input.value=String(page);};
 addText(bar,'span','из '+pages);
 const next=listButton(bar,'Далее →',()=>move(page+1));paginationControls.push({element:next,atBoundary:page>=pages});next.disabled=page>=pages||busy;
 return {page,size,start:(page-1)*size};
}
function renderVacancyList(state){
 const root=$('market-results');root.replaceChildren();if(!state)return;
 const all=[...(state.vacancies||[])].sort((a,b)=>(b.collected_at||'').localeCompare(a.collected_at||''));const query=$('vacancy-filter').value.trim().toLocaleLowerCase();const mode=$('vacancy-completeness').value||'all';
 const vacancies=all.filter(v=>(!query||[v.title,v.employer_name,v.source_text].some(t=>(t||'').toLocaleLowerCase().includes(query)))&&(mode==='all'||(mode==='brief')===(v.import_method==='hh_rss')));
 $('vacancy-count').textContent=all.length+' сохранено';
 if(!vacancies.length){addText(root,'p',all.length?'По заданному фильтру карточек нет. Измените фильтр списка.':'Пока нет сохранённых вакансий. Запустите поиск или добавьте вакансию вручную.');return;}
 const paging=pagination(root,vacancies.length,false);
 const grid=addText(root,'div','');grid.className='vacancy-grid';
 for(const vacancy of vacancies.slice(paging.start,paging.start+paging.size))renderVacancyCard(grid,vacancy);
 if(vacancies.length>paging.size)pagination(root,vacancies.length,false);
 const summary=state.market_summary;
 if(summary?.limitations?.length){const note=addText(root,'details','');note.className='list-limitations';addText(note,'summary','Об источниках и полноте выборки');const list=addText(note,'ul','');for(const text of summary.limitations)addText(list,'li',text);}
}
function renderVacancyCard(parent,vacancy){
 const card=addText(parent,'article','');card.className='vacancy-card compact-card';
 const header=addText(card,'div','');header.className='vacancy-heading';
 const identity=addText(header,'div','');addText(identity,'p',sourceName(vacancy)).className='source-badge';
 addText(identity,'h3',vacancy.title||'Без названия');addText(identity,'p',vacancy.employer_name||'Работодатель не указан').className='employer-name';
 const actions=addText(header,'div','');actions.className='vacancy-actions';
 if(!['hh_api','trudvsem_api'].includes(vacancy.import_method)){
  const edit=listButton(actions,vacancy.import_method==='hh_rss'?'Добавить описание':'Редактировать',()=>editVacancy(vacancy));vacancyButtons.push(edit);
 }
 const remove=listButton(actions,'Удалить',()=>{if(confirm('Удалить вакансию «'+vacancy.title+'»? Текущее сравнение будет сброшено.'))marketAction('/api/vacancy/remove',{vacancy_id:vacancy.vacancy_id});});remove.className='danger-link';vacancyButtons.push(remove);
 addText(card,'p',factValue(vacancy,'income')||'Доход не указан').className='vacancy-income';
 const chips=addText(card,'ul','');chips.className='vacancy-chips';
 for(const [field,label] of [['location','Город'],['work_format','Формат'],['experience','Опыт'],['employment_type','Занятость'],['schedule','График'],['working_hours','Часы']]){
  const value=factValue(vacancy,field);if(value)addText(chips,'li',label+': '+value);
 }
 if(!factValue(vacancy,'work_format'))addText(chips,'li','Формат не указан');
 const sections=vacancySections(vacancy.source_text);
 const excerpt=sections.find(s=>/обязанности|responsibilities/i.test(s.title))||sections.find(s=>/требования|requirements/i.test(s.title))||sections[0];
 if(excerpt?.text)addText(card,'p',excerpt.text.length>230?excerpt.text.slice(0,230)+'…':excerpt.text).className='vacancy-excerpt';
 if(vacancy.import_method==='hh_rss')addText(card,'p','Полного описания пока нет. Откройте источник и добавьте текст.').className='hint';
 const ai=addText(card,'section','');ai.className='vacancy-ai-panel';
 const consentLabel=addText(ai,'label','');consentLabel.className='check';
 const checkbox=addText(consentLabel,'input','');checkbox.type='checkbox';const key=analysisKey(vacancy);
 addText(consentLabel,'span','Разрешаю отправить текст этой вакансии AI-модели. Резюме не передаётся.');
 checkbox.onchange=()=>{if(checkbox.checked)vacancyAnalysisConsents.add(key);else vacancyAnalysisConsents.delete(key);controls();};
 const analyze=listButton(ai,'AI-анализ вакансии',()=>analyzeVacancy(vacancy));analyze.className='primary';
 const status=addText(ai,'p','');status.setAttribute?.('role','status');status.setAttribute?.('aria-live','polite');
 vacancyAnalysisButtons.push({key,checkbox,button:analyze,status,hasResult:!!vacancy.understanding,available:!!current?.vacancy_analysis_configured&&vacancy.import_method!=='hh_rss'});
 if(vacancy.understanding){const result=addText(ai,'details','');addText(result,'summary','Результат AI-анализа');const content=addText(result,'div','');let populated=false;
  const populate=()=>{if(result.open&&!populated){populated=true;renderUnderstanding(content,vacancy.understanding);}};result.ontoggle=populate;
  if(vacancyAnalysisStates.get(key)?.status==='done'){result.open=true;populate();}
 }
 renderExperiencePanel(card,vacancy);
 const footer=addText(card,'div','');footer.className='vacancy-footer';
 if(vacancy.understanding)addText(card,'p','AI-разбор сохранён. Откройте описание, чтобы посмотреть задачи, требования и цитаты.').className='hint';
 if(/^https?:\/\//i.test(vacancy.source_url||'')){const link=addText(footer,'a','Открыть на сайте ↗');link.href=vacancy.source_url;link.target='_blank';link.rel='noopener noreferrer';}
 let published='';try{published=JSON.parse(vacancy.source_payload_json||'{}')['creation-date']||JSON.parse(vacancy.source_payload_json||'{}').published_at||JSON.parse(vacancy.source_payload_json||'{}').pubDate||'';}catch{}
 if(published)addText(footer,'span','Опубликовано: '+String(published).slice(0,10));
 const details=addText(card,'details','');details.className='vacancy-description';addText(details,'summary','Описание, обязанности и требования');
 const body=addText(details,'div','');let rendered=false;
 details.ontoggle=()=>{if(!details.open||rendered)return;rendered=true;
  for(const section of sections){addText(body,'h4',section.title);addText(body,'p',section.text).className='description-text';}
  if(!sections.length)addText(body,'p','Источник не предоставил текст описания.');
  renderConditions(body,vacancy,null);
  if(vacancy.requirements?.length){addText(body,'h4','Извлечённые технологии');const tags=addText(body,'ul','');tags.className='vacancy-chips';for(const r of vacancy.requirements)addText(tags,'li',(r.label||r.skill_id)+(r.must_have?' · требуется':' · будет плюсом'));}
  if(vacancy.extraction_warnings?.length){const notes=addText(body,'details','');addText(notes,'summary','Что требует уточнения');for(const warning of vacancy.extraction_warnings)addText(notes,'p',warning);}
 };
}
