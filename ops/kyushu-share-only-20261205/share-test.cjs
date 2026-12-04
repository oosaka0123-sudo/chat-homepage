const assert=require('node:assert/strict');
const fs=require('node:fs'), path=require('node:path'), vm=require('node:vm');
const js=fs.readFileSync(path.join(__dirname,'assets/ks-share-v1.js'),'utf8');
async function test(route,mode) {
 const clean='https://kyushu.rss7.net'+route;
 const actions=[]; let click;
 const button={disabled:false,addEventListener:(n,fn)=>{assert.equal(n,'click');click=fn}};
 const status={textContent:''};
 const group={querySelector:s=>s.includes('button')?button:status};
 const nav={};
 if(mode!=='manual') nav.clipboard={writeText:async url=>{assert(button.disabled);actions.push(['copy',url]);if(mode==='denied')throw Error('denied')}};
 if(['native','cancel','reject','not-supported'].includes(mode)) nav.share=async data=>{
   assert(button.disabled);assert.equal(data.title,'Test');actions.push(['share',data.url]);
   if(mode==='cancel'||mode==='reject')throw {name:mode==='cancel'?'AbortError':'Error'};
 };
 if(mode==='not-supported')nav.canShare=()=>false;
 vm.runInNewContext(js,{URL,navigator:nav,document:{title:'Test',querySelector:()=>group},window:{location:{href:clean+'?example=1#entry'},prompt:(m,url)=>actions.push(['manual',url])}});
 await click();assert.equal(button.disabled,false);
 const expected={copy:['copy'],manual:['manual'],native:['share'],cancel:['share'],reject:['share','copy'],denied:['copy','manual'],'not-supported':['copy']}[mode];
 assert.deepEqual(actions,expected.map(a=>[a,clean]));
 assert.equal(Boolean(status.textContent),expected.includes('copy')&&!expected.includes('manual'));
}
(async()=>{for(const route of ['/','/guide/kizakihama/','/spots/okuragahama/','/app/'])for(const mode of ['copy','manual','native','cancel','reject','denied','not-supported'])await test(route,mode);console.log('PASS: 28 share cases');})().catch(err=>{console.error(err);process.exitCode=1});
