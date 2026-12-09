'use strict';
let vacancyPage=1, comparisonPage=1, vacancyPageSize=10;
let paginationControls=[];
function updatePaginationControls(){for(const item of paginationControls)item.element.disabled=busy||item.atBoundary;}
const manualConditionFields={income:'Уровень дохода',location:'Город',experience:'Опыт работы',work_format:'Формат работы',employment_type:'Тип занятости',contract_type:'Оформление',schedule:'График',working_hours:'Рабочие часы'};

function selectVacancySource(){
 const selected=$('vacancy-source').value||'trud';
 for(const name of ['trud','rss','hh'])$('source-'+name).hidden=name!==selected;
}
function resetVacancyNavigation(){vacancyPage=1;comparisonPage=1;$('vacancy-filter').value='';$('vacancy-completeness').value='all';}
function initVacancyUI(){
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
 const footer=addText(card,'div','');footer.className='vacancy-footer';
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
