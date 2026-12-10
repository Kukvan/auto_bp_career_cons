const original=$('Prepare comparison review').first().json.original;
const item=$input.first().json;let raw=item.text??item.response??item.output;
if(raw&&typeof raw==='object'&&typeof raw.text==='string')raw=raw.text;
try{
 const parsed=typeof raw==='string'?JSON.parse(raw.trim().replace(/^```(?:json)?\s*|\s*```$/g,'')):raw;
 if(!Array.isArray(parsed?.reviews)||parsed.reviews.length!==original.assessments.length)throw Error('Missing reviews');
 const expected=new Set(original.assessments.map(row=>row.claim_index));
 for(const row of parsed.reviews){
  if(!row||Object.keys(row).sort().join(',')!=='claim_index,reasons,verdict'||!Number.isInteger(row.claim_index)||!expected.delete(row.claim_index)||!['supported','needs_review'].includes(row.verdict))throw Error('Invalid review');
  if(!Array.isArray(row.reasons)||row.reasons.length>5||row.reasons.some(reason=>typeof reason!=='string'||!reason.trim()||reason.length>1000)||(row.verdict==='needs_review')!==Boolean(row.reasons.length))throw Error('Invalid reasons');
 }
 return [{json:{...original,reviews:parsed.reviews}}];
}catch{
 // Preserve the validated extraction when reviewer fails. No invented reviewer verdicts.
 return [{json:{...original,review_error:'content_review_unavailable'}}];
}
