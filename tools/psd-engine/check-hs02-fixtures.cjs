'use strict';

// HS-02 slice 1: mechanical length check for the S2 / S4a / S4b stress fixtures.
// Pure data check; no fonts, renders or native dependencies.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');

const data=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures','hs02-stress-strings.json'),'utf8'));
const HAN=/^\p{Script=Han}$/u;
const byId=new Map(data.fixtures.map(f=>[f.id,f]));
assert.deepEqual([...byId.keys()],['S2','S4a','S4b']);

for(const f of data.fixtures){
  assert.equal(f.lines.length,2,f.id+' must be two lines');
  const counts=f.lines.map(line=>{
    const chars=Array.from(line);
    assert(chars.every(c=>HAN.test(c)),f.id+' must be CJK-only: '+line);
    return chars.length;
  });
  const units=counts.map(n=>n*data.units_per_cjk_char);
  const over=counts.some(n=>n>f.max_chars_per_line)||units.some(u=>u>f.max_units_per_line);
  const shown=counts.map(n=>n+'/'+f.max_chars_per_line).join(', ');
  if(f.expect==='pass'){
    assert(counts.every(n=>n===f.max_chars_per_line),f.id+' must be exactly '+f.max_chars_per_line+' chars per line, got '+shown);
    assert(units.every(u=>u===f.max_units_per_line),f.id+' must be exactly '+f.max_units_per_line+' units per line');
    console.log(f.id+' = '+shown+' chars per line ('+units.join(', ')+' units) -> within limit');
  }else{
    assert.equal(f.expect,'reject_over_limit');
    assert(over,f.id+' must exceed the limit');
    assert(counts.every(n=>n>f.max_chars_per_line),f.id+' must exceed the limit on every line');
    console.log(f.id+' = '+shown+' chars per line ('+units.join(', ')+' units) -> OVER LIMIT (rejection fixture)');
  }
}
console.log('HS-02 fixture length check passed.');
