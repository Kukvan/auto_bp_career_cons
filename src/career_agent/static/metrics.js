'use strict';
const el=id=>document.getElementById(id);
const names={completed:'Успех',failed:'Ошибка',stopped:'Остановлено',interrupted:'Прервано',running:'Выполняется',stopping:'Останавливается'};
const steps={analyze:'Разбор вакансии',compare:'Сопоставление',unknown:'Шаг не зафиксирован'};
const codes={workflow_error:'Ошибка workflow n8n',webhook_not_found:'Webhook не найден',access_denied:'Доступ отклонён',rate_limit:'Лимит запросов',http_error:'Ошибка HTTP',timeout:'Таймаут',connection_error:'Нет соединения',invalid_json:'Невалидный JSON',invalid_response:'Структура или цитаты',case_changed:'Кейс изменён',internal_error:'Внутренняя ошибка',interrupted:'Перезапуск сервера',unknown:'Причина не зафиксирована'};
const nextAction={workflow_error:'Открыть execution n8n и проверить красный узел; затем повторить проблемный шаг.',timeout:'Проверить, не завершился ли workflow в n8n; повтор не запускать вслепую.',connection_error:'Проверить сеть и execution n8n перед повтором.',invalid_json:'Проверить конец ответа модели, лимит вывода и узел ответа.',invalid_response:'Проверить структуру и точные цитаты. Не принимать неподтверждённый результат.',case_changed:'Обновить кейс и запустить обработку актуальных данных.',interrupted:'Проверить execution n8n, затем вручную продолжить недостающие шаги.'};
let live=false, token='', bundle=null, view=null, page=1, errorFilter=null, timer=null;
const text=(parent,tag,value)=>{const node=document.createElement(tag);node.textContent=value;parent.append(node);return node;};
const date=value=>value?new Date(value).toLocaleString('ru-RU',{timeZone:'UTC'})+' UTC':'Нет даты';
const number=value=>value===null||value===undefined?'Нет данных':Number(value).toLocaleString('ru-RU',{maximumFractionDigits:2});
function renderCards(){
 for(const id of ['flow-metrics','stock-metrics'])el(id).replaceChildren();
 const previous=new Map(view.previous.metrics.map(m=>[m.id,m]));
 for(const metric of view.current.metrics){
  const card=text(el(metric.group==='flow'?'flow-metrics':'stock-metrics'),'article','');card.className='metric-card';
  text(card,'h3',metric.title);const value=text(card,'p',number(metric.value));value.className='metric-value';text(value,'span',' '+metric.unit).className='metric-unit';
  if(metric.numerator!==null)text(card,'p','Расчёт: '+metric.numerator+' / '+metric.denominator).className='metric-note';
  else if(metric.denominator!==null)text(card,'p','Наблюдений: '+metric.denominator).className='metric-note';
  const before=previous.get(metric.id);
  if(metric.group==='stock')text(card,'p','Состояние на '+date(view.generated_at)+'. Исторического сравнения нет.').className='metric-note';
  else if(before?.value!==null&&before?.value!==undefined&&metric.value!==null){
   const delta=metric.value-before.value;const label=text(card,'p','Предыдущий период: '+number(before.value)+' '+metric.unit+' · изменение '+(delta>0?'+':'')+number(delta)+' '+(metric.unit==='%'?'п.п.':metric.unit));label.className='metric-delta';
   if(delta&&metric.direction!=='neutral')label.className+=' '+((delta>0)===(metric.direction==='up')?'good':'bad');
  }else text(card,'p','Предыдущий период: '+(before?number(before.value):'нет сопоставимого значения')).className='metric-note';
  if(metric.target!==null&&metric.target!==undefined)text(card,'p','Пилотный ориентир: '+(metric.direction==='up'?'не менее ':'не более ')+metric.target+' '+metric.unit+'; не SLA.').className='metric-target';
 }
}
function renderJournal(){
 const root=el('journal');root.replaceChildren();el('journal-pages').replaceChildren();
 const filter=el('journal-filter').value;
 const rows=view.current.journal.filter(j=>(filter==='all'||j.status===filter||(filter==='running'&&j.status==='stopping'))&&(!errorFilter||(j.error_code===errorFilter.code&&(j.step||'unknown')===errorFilter.step)));
 const pages=Math.max(1,Math.ceil(rows.length/10));page=Math.min(page,pages);
 el('clear-error').hidden=!errorFilter;
 if(!rows.length){text(root,'p','В выбранном периоде и фильтре запусков нет.').className='empty';return;}
 const table=text(root,'table','');text(table,'caption','Когорта из '+view.current.cohort_size+' запусков; в фильтре '+rows.length+'. По 10 строк на страницу.');const head=text(text(table,'thead',''),'tr','');
 for(const title of ['Запуск / кейс','Начало','Обновление / конец','Исход','Прогресс','Шаг','Причина','Что проверить'])text(head,'th',title);
 const body=text(table,'tbody','');
 for(const job of rows.slice((page-1)*10,page*10)){
  const row=text(body,'tr','');const identity=text(row,'td',job.job_ref);text(identity,'small',job.case_ref);if(job.retry_of)text(identity,'small','Повтор '+job.retry_of);
  text(row,'td',date(job.started_at));text(row,'td',date(job.ended_at));const status=text(text(row,'td',''),'span',names[job.status]);status.className='badge '+job.status;
  text(row,'td',job.completed+' / '+job.total);text(row,'td',steps[job.step||'unknown']);text(row,'td',job.error_code?(codes[job.error_code]||job.error_code):'—');text(row,'td',job.error_code?(nextAction[job.error_code]||'Проверить журнал workflow и настройки; при необходимости повторить шаг вручную.'):'—');
 }
 const prev=text(el('journal-pages'),'button','Назад');prev.disabled=page<=1;prev.onclick=()=>{page--;renderJournal();};text(el('journal-pages'),'span',page+' / '+pages);const next=text(el('journal-pages'),'button','Далее');next.disabled=page>=pages;next.onclick=()=>{page++;renderJournal();};
}
function render(){
 el('period-label').textContent='Когорта: '+date(view.current.period.start)+' — '+date(view.current.period.end)+' (правая граница исключена).';
 el('freshness').textContent='Обновлено: '+date(view.generated_at)+' · '+view.stock.cases+' кейсов · '+view.stock.full_vacancies+' полных описаний.';
 el('stock-asof').textContent='На дату обновления';el('data-quality').textContent=JSON.stringify(view.quality,null,2);
 const attention=el('attention');attention.replaceChildren();
 const failures=(view.current.counts.failed||0)+(view.current.counts.interrupted||0);
 text(attention,'strong',failures||view.stock.open_feedback?'Требуется внимание':'Состояние наблюдения');
 text(attention,'p','Неуспешных исходов: '+failures+'; остановок пользователем: '+(view.current.counts.stopped||0)+'; текущих замечаний: '+view.stock.open_feedback+'.');
 if(view.current.outcomes<20)text(attention,'p','Малая выборка: '+view.current.outcomes+' исходов из рекомендуемых минимум 20. Вывод о стабильности преждевременен.');
 if(Object.keys(view.quality).some(k=>!k.includes('excluded')&&view.quality[k]))text(attention,'p','Есть ограничения качества источника. Откройте блок «Источники, пропуски и ограничения».');
 if(Date.now()-Date.parse(view.generated_at)>86400000)text(attention,'p','Снимок старше суток. Для новых данных требуется обновление источника и повторный экспорт.');
 renderCards();const daily=el('daily');daily.replaceChildren();
 if(!view.current.daily.length)text(daily,'p','Запусков за период нет.').className='empty';
 else {const table=text(daily,'table','');const head=text(text(table,'thead',''),'tr','');for(const title of ['Дата UTC','Всего заданий','Успех','Ошибка / прервано','Остановлено','Активно'])text(head,'th',title);const max=Math.max(...view.current.daily.map(d=>Object.values(d.counts).reduce((a,b)=>a+b,0)));for(const d of view.current.daily){const row=text(table,'tr','');text(row,'td',d.day);const total=Object.values(d.counts).reduce((a,b)=>a+b,0),cell=text(row,'td',String(total)),meter=text(cell,'meter','');meter.min=0;meter.max=max;meter.value=total;meter.setAttribute('aria-label',d.day+': '+total+' заданий');text(row,'td',String(d.counts.completed||0));text(row,'td',String((d.counts.failed||0)+(d.counts.interrupted||0)));text(row,'td',String(d.counts.stopped||0));text(row,'td',String((d.counts.running||0)+(d.counts.stopping||0)));}}
 const groups=el('error-groups');groups.replaceChildren();
 if(!view.current.error_groups.length)text(groups,'p','Неуспешных исходов в этой когорте нет.').className='empty';
 for(const group of view.current.error_groups){const button=text(groups,'button','');button.className='error-group';text(button,'span',(codes[group.code]||group.code)+' · '+steps[group.step]+' · '+group.count+' '+(group.count>1?'повторяющихся случаев':'случай'));const meter=text(button,'meter','');meter.min=0;meter.max=Math.max(1,failures);meter.value=group.count;button.onclick=()=>{errorFilter=group;page=1;el('journal-filter').value='all';renderJournal();el('journal').scrollIntoView?.({behavior:'smooth'});};}
 renderJournal();el('status').textContent='Данные загружены. '+(live?'Автообновление каждые 30 секунд.':'Опубликованный снимок: новые события появляются после повторного экспорта.');
}
async function load(){
 el('refresh').disabled=true;
 try{
  if(live){const response=await fetch('/api/metrics?days='+el('period').value,{headers:{'X-Local-Token':token}});if(!response.ok)throw Error('HTTP '+response.status);view=await response.json();}
  else view=bundle.views[el('period').value];
  render();
 }catch(error){el('status').textContent='Не удалось обновить метрики: '+error.message+'. Показанные ранее значения могли устареть.';}
 finally{el('refresh').disabled=false;}
}
el('period').onchange=()=>{page=1;errorFilter=null;load();};el('refresh').onclick=load;el('journal-filter').onchange=()=>{page=1;renderJournal();};el('clear-error').onclick=()=>{errorFilter=null;page=1;renderJournal();};
el('download').onclick=async()=>{try{let data=bundle;if(live){const response=await fetch('/api/metrics/export',{headers:{'X-Local-Token':token}});if(!response.ok)throw Error('HTTP '+response.status);data=await response.json();}const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='career-process-metrics.json';a.click();URL.revokeObjectURL(url);}catch(error){el('status').textContent='Экспорт не выполнен: '+error.message;}};
(async()=>{try{try{const response=await fetch('metrics-data.json');if(response.ok){const candidate=await response.json();if(candidate.views)bundle=candidate;}}catch{}if(!bundle){const response=await fetch('/api/session');if(!response.ok)throw Error('Снимок не найден');token=(await response.json()).token;live=true;}el('mode').textContent=live?'Локальная база · живые данные':'Обезличенный снимок';await load();if(live)timer=setInterval(load,30000);}catch(error){el('status').textContent='Нет источника данных: '+error.message;}})();
