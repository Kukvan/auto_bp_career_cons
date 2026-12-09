const source=$('Prepare vacancy prompt').first().json;
const item=$input.first().json;let raw=item.text??item.response??item.output;
if(raw&&typeof raw==='object'&&typeof raw.text==='string')raw=raw.text;
let parsed;try{parsed=typeof raw==='string'?JSON.parse(raw.replace(/^```(?:json)?\s*|\s*```$/g,'')):raw;}catch{throw new Error('Model returned invalid JSON');}
if(!parsed||!Array.isArray(parsed.claims)||parsed.claims.length<1||parsed.claims.length>100||!Array.isArray(parsed.questions)||parsed.questions.length>20)throw new Error('Invalid extraction structure');
function originalQuote(quote){
 if(typeof quote!=='string'||!quote.trim())return null;
 if(source.vacancy_text.includes(quote))return quote;
 const words=quote.trim().split(/\s+/).map(part=>part.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'));
 const match=source.vacancy_text.match(new RegExp(words.join('\\s+'),'iu'));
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
