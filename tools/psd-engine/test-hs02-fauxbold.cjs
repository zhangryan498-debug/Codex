'use strict';

// HS-02 slice 1: fauxBold must not double-bold a weighted PostScript face (spec §4.2),
// and applyComponentPatch must accept a fauxBold override.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {fauxBoldFor,textDescriptor,render,applyComponentPatch}=require('./engine.cjs');

const textElement=extra=>({id:'QA-E002',type:'text',role:'text',x:12,y:14,width:136,height:40,
  text:'Editable text',fontFamily:'Arial',fontSize:18,textInsetY:4,fill:'#202020',...extra});

async function main(){
  // 1. Weighted PostScript names suppress fauxBold at weight >= 600.
  for(const suffix of ['Bold','Medium','SemiBold','Heavy']){
    for(const weight of [600,700,900]){
      const e=textElement({fontWeight:weight,psdFontName:'SourceHanSansSC-'+suffix});
      assert.equal(fauxBoldFor(e),false,suffix+'@'+weight);
      assert.equal(textDescriptor(e).style.fauxBold,false,suffix+'@'+weight+' descriptor');
    }
  }
  // 2. Regular-named fonts at weight >= 600 still get fauxBold.
  for(const name of [undefined,'SourceHanSansSC-Regular','MicrosoftYaHei','ArialMT']){
    const e=textElement({fontWeight:700,psdFontName:name});
    assert.equal(fauxBoldFor(e),true,String(name));
    assert.equal(textDescriptor(e).style.fauxBold,true,String(name)+' descriptor');
  }
  assert.equal(fauxBoldFor(textElement({fontWeight:400})),false,'regular weight unchanged');
  assert.equal(fauxBoldFor(textElement({fontWeight:700,psdFontName:'SourceHanSansSC-Bolder'})),true,'anchored suffix only');
  // Explicit layout value wins.
  assert.equal(fauxBoldFor(textElement({fontWeight:700,fauxBold:false})),false,'explicit false');
  assert.equal(fauxBoldFor(textElement({fontWeight:400,psdFontName:'SourceHanSansSC-Bold',fauxBold:true})),true,'explicit true');
  console.log('fauxBold suppression passed: -Bold/-Medium/-SemiBold/-Heavy false, regular names true.');

  // 3. applyComponentPatch accepts a fauxBold patch and the PSD reads it back.
  const tempRoot=fs.realpathSync(os.tmpdir());
  const scratch=fs.realpathSync(fs.mkdtempSync(path.join(tempRoot,'dt-psd-hs02-')));
  if(path.dirname(scratch)!==tempRoot||!path.basename(scratch).startsWith('dt-psd-hs02-'))throw Error('Unexpected scratch directory.');
  try{
    const layout={schema:'dt-layout-v1',id:'SYNTHETIC-HS02-FAUXBOLD',width:160,height:96,elements:[
      {id:'QA-E001',type:'rect',role:'background',x:0,y:0,width:160,height:96,fill:'#f7f4ee'},
      textElement({fontWeight:700}),
    ]};
    const baseline=await render(layout,scratch,path.join(scratch,'v0'));
    assert.equal(baseline.nativeText.texts[0].style.fauxBold,true,'baseline fauxBold true');
    const result=await applyComponentPatch(layout,scratch,{selectedId:'QA-E002',changes:{fauxBold:false}},path.join(scratch,'v1'),undefined,baseline);
    assert.equal(result.layout.elements[1].fauxBold,false,'patched layout keeps fauxBold');
    assert.equal(result.manifest.nativeText.texts[0].style.fauxBold,false,'PSD readback fauxBold false');
    assert.equal(result.check.pass,true,'unselected layers unchanged');
    console.log('applyComponentPatch accepted a fauxBold patch; PSD readback fauxBold=false.');
  }finally{
    fs.rmSync(scratch,{recursive:true,force:true});
  }
}

main().catch(error=>{console.error(error.stack||error);process.exitCode=1;});
