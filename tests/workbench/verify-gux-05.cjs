'use strict'
// Use disposable PH/CN fixtures from verify-m3-ui-compare.cjs (no generation).
// node verify-gux-05.cjs --emit PH_PORT CN_PORT -> run in the built-in browser
// at 1280x800, then node verify-gux-05.cjs capture.json on the returned object.
const fs = require('node:fs')

async function capture(page, ports) {
  const results = {}
  for (const site of ['PH', 'CN']) {
    const ph = site === 'PH'
    await page.open('http://127.0.0.1:' + ports[site] + '/')
    await page.wait({target:'#m3-case option:nth-child(2)'})
    await page.click('role=button[name="商品任务"]')
    const value = await page.eval("document.querySelector('#m3-case').options[1].value")
    await page.select('#m3-case', [value])
    if (ph) {
      try { await page.wait({target:'#m3-ph-history summary', timeoutMs:1500}) }
      catch {
        await page.click('#m3-ph-history button')
        await page.wait({target:'#m3-ph-history summary'})
      }
    } else await page.wait({target:'#m3-cn-workspace input[name=reason_id]'})
    results[site] = await page.eval(`(async()=>{
    const ph=${ph}
    const root=document.querySelector(ph?'#m3-ph-history':'#m3-cn-workspace')
    const details=[...root.querySelectorAll('details')].find(d=>d.querySelector('summary').textContent==='不可修改的历史与回执')
    if(!root.offsetHeight || details.open || innerWidth!==1280 || innerHeight!==800) throw Error('Wrong history or viewport')
    const radios=['existing','new'].map(id=>document.querySelector('#workspace-image-'+id))
    const targets=radios.concat(radios.map(r=>r.closest('label')))
    const frame=()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))
    await document.fonts.ready
    document.documentElement.dataset.motion='reduced'
    const bar=document.querySelector('#poster-form .form-bottom')
    if (!bar?.contains(document.querySelector('#make-poster'))) throw Error('Missing poster actions')
    const rows=[]
    for(const sized of [false,true]){
      window.scrollTo({top:0,behavior:'instant'})
      if(sized){
        document.documentElement.style.overflow='hidden'
        document.body.style.cssText+=';width:1366px;height:768px;overflow:auto;scrollbar-width:none'
      }
      await frame()
      if (sized && (document.body.clientWidth!==1366 || document.body.clientHeight!==768))
        throw Error('Wrong sized body')
      const sc=sized?document.body:document.scrollingElement
      const height=sized?768:800
      const first=Math.max(0,Math.ceil(Math.max(...targets.map(e=>e.getBoundingClientRect().bottom))-height))
      const positions=ph?(sized?[400,500,510]:[350,470]):(sized?[1284,1542]:[1252,1542])
      for(const y of [...new Set([...positions,first])].sort((a,b)=>a-b)){
        sc.scrollTo({top:y,behavior:'instant'})
        await frame()
        const hits=targets.map((e,i)=>{
          const r=e.getBoundingClientRect(),x=r.x+r.width/2,b=r.y+r.height/2
          const t=document.elementFromPoint(x,b), radio=radios[i%2]
          const action=bar.contains(t)
          const ok=t===radio||t?.closest('label')?.control===radio
          return {target:t?.id||t?.tagName||'offscreen',action,ok}
        })
        rows.push({sized,y,actual:sc.scrollTop,first:y===first,hits})
      }
    }
    return rows
    })()`)
  }
  return results
}

const [arg, ph, cn] = process.argv.slice(2)
if (arg === '--emit') {
  const ports = {PH:Number(ph), CN:Number(cn)}
  if (ports.PH === ports.CN || !Object.values(ports).every(n =>
    Number.isInteger(n) && n > 1024 && n <= 65535 && n !== 8788))
    throw Error('Expected two disposable fixture ports')
  console.log('return await (' + capture + ')(page,' + JSON.stringify(ports) + ')')
} else {
  const results = JSON.parse(fs.readFileSync(arg || 0, 'utf8').replace(/^\uFEFF/, ''))
  for (const site of ['PH','CN']) {
    for (const sized of [false,true]) {
      const positions = site === 'PH' ? (sized ? [400,500,510] : [350,470])
        : (sized ? [1284,1542] : [1252,1542])
      const rows = results[site].filter(r => r.sized === sized)
      let pass = rows.some(r => r.first) && positions.every(y => rows.some(r => r.y === y))
      for (const row of rows) {
        const hits = row.hits.filter(h => h.ok === true).length
        const actions = row.hits.filter(h => h.action === true).length
        const clear = row.actual === row.y && row.hits.length === 4 && hits === 4 &&
          row.hits.every(h => h.action === false)
        pass &&= clear
        console.log(site, sized ? '1366x768 body' : '1280x800', row.y, row.first ? 'first' : 'recorded',
          hits + '/4', 'bar=' + actions)
      }
      console.log(site, pass ? 'PASS' : 'FAIL')
      if (!pass) process.exitCode = 1
    }
  }
}
