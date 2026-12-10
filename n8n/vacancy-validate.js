const source=$('Prepare vacancy prompt').first().json;
const item=$input.first().json;let raw=item.text??item.response??item.output;
if(raw&&typeof raw==='object'&&typeof raw.text==='string')raw=raw.text;
// Only remove a complete Markdown wrapper; never repair or accept truncated JSON.
let parsed;
if(typeof raw==='string'){
 let text=raw.trim();
 const fenced=text.match(/^```(?:json)?\s*\n?([\s\S]*?)\s*```$/i);
 if(fenced)text=fenced[1].trim();
 try{parsed=JSON.parse(text);}catch{
  const reason=item.finish_reason??item.response_metadata?.finish_reason;
  const hint=reason==='length'?' Output token limit reached.':(!text.endsWith('}')?' Output may be truncated or contain extra text.':' Check JSON syntax and escaped quotation marks in model output.');
  throw new Error('Model returned invalid JSON (mode='+(source.mode??'extract')+', characters='+text.length+').'+hint+' No partial result accepted.');
 }
}else parsed=raw;
if(source.mode==='compare'){
 const rows=parsed?.assessments;
 if(!Array.isArray(rows)||rows.length!==source.claims.length)throw new Error('Comparison must cover every claim');
 const expected=new Set(source.claims.map(c=>c.claim_index));
 for(const [index,row] of rows.entries()){
  if(!row||!Number.isInteger(row.claim_index)||!expected.delete(row.claim_index))throw new Error('Unknown or duplicate claim_index at assessment '+index);
  if(!['full','partial','unknown'].includes(row.status)||typeof row.explanation!=='string'||!row.explanation.trim()||row.explanation.length>2500)throw new Error('Invalid assessment '+index);
  if(!Array.isArray(row.resume_quotes)||row.resume_quotes.length>5||(['full','partial'].includes(row.status)&&row.resume_quotes.length===0))throw new Error('Assessment needs resume evidence '+index);
  let rejectedQuotes=0;
  row.resume_quotes=row.resume_quotes.flatMap(quote=>{
   if(typeof quote!=='string'||quote.length>10000)throw new Error('Invalid resume quote '+index);
   const original=originalQuote(quote,source.resume_text);
   if(!original){rejectedQuotes++;return [];}
   return [original];
  });
  if(rejectedQuotes){
   row.status='unknown';
   row.explanation='Не удалось подтвердить оценку: '+rejectedQuotes+' цитат модели не совпали с исходным резюме и исключены. Исходное обоснование модели не используется; требуется повторная проверка этого пункта.';
  }
  if(Object.keys(row).some(k=>!['claim_index','status','explanation','resume_quotes'].includes(k)))throw new Error('Unexpected assessment fields');
 }
 return [{json:{vacancy_id:source.vacancy_id,source_sha256:source.source_sha256,
  resume_sha256:source.resume_sha256,claims_sha256:source.claims_sha256,assessments:rows}}];
}
if(!parsed||!Array.isArray(parsed.claims)||parsed.claims.length<1||parsed.claims.length>100||!Array.isArray(parsed.questions)||parsed.questions.length>20)throw new Error('Invalid extraction structure');
function originalQuote(quote,text=source.vacancy_text){
 if(typeof quote!=='string'||!quote.trim())return null;
 if(text.includes(quote))return quote;
 const words=quote.trim().split(/\s+/).map(part=>part.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'));
 const match=text.match(new RegExp(words.join('\\s+'),'iu'));
 return match?match[0]:null;
}
for(const [index,claim] of parsed.claims.entries()){
 if(!claim||!['task','requirement','condition'].includes(claim.kind)||!['must','nice','unclear'].includes(claim.importance)||typeof claim.text!=='string'||!claim.text.trim()||claim.text.length>2000||typeof claim.quote!=='string'||!claim.quote.trim()||claim.quote.length>10000)throw new Error('Invalid claim at claims['+index+']');
 const quote=originalQuote(claim.quote);
 if(!quote)throw new Error('Quote not found at claims['+index+']: '+JSON.stringify(claim.quote.slice(0,180)));
 claim.quote=quote;
 if(claim.kind!=='requirement')claim.importance='unclear';
 if(Object.keys(claim).some(key=>!['kind','text','quote','importance'].includes(key)))throw new Error('Unexpected claim fields');
}
if(parsed.questions.some(q=>typeof q!=='string'||!q.trim()||q.length>1000))throw new Error('Invalid questions');
return [{json:{vacancy_id:source.vacancy_id,source_sha256:source.source_sha256,claims:parsed.claims,questions:parsed.questions}}];
