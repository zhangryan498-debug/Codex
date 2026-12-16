"use strict";
// Loopback stand-in for the customer model catalogue and ordinary API (A1, round 3).
// Reused from .local/workspace-v5-chain-qa/fixture.cjs; changes: the port comes from argv
// (0 = any free port, printed as "<tag> <port>"), the reply mode of each new session comes
// from an argv queue instead of a control request, and the final acknowledgement is answered
// at once, so the journey script never has to call this origin. Node built-ins only.
// Usage: node customer-stand-in.cjs <port|0> [mode,mode,...]
const http = require("node:http");
const assert = require("node:assert/strict");

// argv is read only when run directly; a require() from the journey must not parse its flags.
const cli = require.main === module ? process.argv : [];
let port = Number(cli[2] || 0);
let host = "127.0.0.1:" + port;
let origin = "http://" + host;
const tag = "dt-v5-chain-local-fixture";
const records = [];
const sessions = new Map();
const waitingAcknowledgements = new Map();
const id = /^[0-9a-f]{32}$/;
const sha = /^[0-9a-f]{64}$/;
const opening = Object.freeze({
  product: "Desk display stand QA",
  facts: ["Rounded edges","Wide base"],
  detail_facts:{fit:"For small desks",quality:"Rounded plastic",spec:"20 cm wide",use:"Set on desk"},
});
const order = ["dt_cn_poster_selling_point","dt_cn_poster_layout_skill","dt_cn_main_and_long_detail_skill","cn_shop_poster_version_receive"];
const modes = ["success","wrong-task","wrong-version","wrong-nonce","no-tool"];
const queue = String(cli[3] || "").split(",").filter(Boolean);
assert(queue.every(mode => modes.includes(mode)), "Unknown stand-in mode");
let nextMode = queue.shift() || "success";
const catalog = [{model:"qwen-plus",capabilities:["TG"],features:["function-calling"]}];
const compatibleCatalog = [
  ...["qwen3.8-max","qwen3.8-flash","qwen3.7-max","qwen3.7-plus","deepseek-v3.2",
      "namespace/new-chat:latest","qwen-image-edit-plus","wan2.6-i2v-flash"].map(id => ({id})),
  {id:"render-kit-01",capabilities:["IG"]},
  {id:"render-kit-02",type:"video_generation"},
];
const sectionTitles = {fit:"\u5546\u54c1\u4e0e\u9002\u914d",quality:"\u7ed3\u6784\u4e0e\u54c1\u8d28",spec:"\u5c3a\u5bf8\u4e0e\u89c4\u683c",use:"\u4f7f\u7528\u8bf4\u660e"};
const cardTitles = {feature:"\u5546\u54c1\u4e3b\u56fe",advantage:"\u5546\u54c1\u7279\u70b9",benefit:"\u9002\u914d\u8bf4\u660e",proof:"\u7ed3\u6784\u8bf4\u660e",scene:"\u4f7f\u7528\u8bf4\u660e"};
const rect = (x,y,width,height,style) => ({x,y,width,height,...style});
const objects = {
  B01:rect(0,0,720,880,{fill:"#E8F0EE"}),
  M01:rect(32,40,656,288,{fill:"#FDFDFC"}),
  T01:rect(56,72,608,111,{fill:"#12332F",fontSize:34}),
  T02:rect(56,195,608,100,{fill:"#24433F",fontSize:24}),
  I01:rect(62,365,596,455),
};
function json(response, status, data) {
  response.writeHead(status,{"Content-Type":"application/json","Cache-Control":"no-store"});
  response.end(JSON.stringify(data));
}
async function body(request) {
  const chunks=[];
  let size=0;
  for await (const chunk of request) {
    size += chunk.length;
    assert(size <= 64*1024);
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}
function validResult(result, stage, session) {
  const {task_id,version}=session.key;
  assert.equal(result.task_id,task_id);
  assert.equal(result.version,version);
  if (result.status==="failed") return false;
  assert.equal(result.status,"ok");
  assert.match(result.nonce,id);
  assert(!session.results.some(prior=>prior.nonce===result.nonce));
  if (stage===0) {
    assert.deepEqual(result.copy,{title:opening.facts[0],subtitle:opening.facts[1]});
    assert(["image-selling-point-creative","kiwi-image-selling-point"].includes(result.skill) || typeof result.skill==="string" && result.skill.length>0);
    assert.match(result.skill_sha256,sha);
    assert.match(result.copy_receipt_sha256,sha);
  } else if (stage===1) {
    assert.match(result.release_sha256,sha);
    assert.match(result.layout_skill_receipt_sha256,sha);
    assert.equal(result.local_approval,true);
    assert.deepEqual(result.dimensions_px,[720,880]);
    assert.equal(result.editable_native_text_layers,2);
  } else if (stage===2) {
    assert.equal(result.same_sku_v1,true);
    assert.match(result.visual_receipt_sha256,sha);
  } else {
    assert.equal(result.same_sku_v1,true);
    assert.match(result.visual_receipt_sha256,sha);
    assert.match(result.receipt_task_id,id);
    assert.match(result.receipt_sha256,sha);
    assert.equal(result.release_sha256,session.results[1].release_sha256);
  }
  return true;
}
function modelMessage(session, stage) {
  const {mode,key,results}=session;
  const complete = (content)=>({role:"assistant",content:JSON.stringify(content)});
  if (stage>=order.length) return complete({status:"completed",result_nonce:results.at(-1).nonce});
  if (mode==="no-tool") return {role:"assistant",content:"Ordinary text intentionally returned without tool execution."};
  const facts=opening.detail_facts;
  const cards=Object.fromEntries(Object.entries({
    feature:opening.facts[0],advantage:opening.facts[1],benefit:facts.fit,proof:facts.quality,scene:facts.use,
  }).map(([slot,subtitle])=>[slot,{title:cardTitles[slot],subtitle}]));
  const modules=Object.fromEntries(Object.entries(facts).map(([section,body])=>[section,{title:sectionTitles[section],body}]));
  const args={...key,...[
    {title:opening.facts[1],subtitle:opening.facts[0]},
    {selling_point_result_id:results[0]?.nonce,objects},
    {layout_result_id:results[1]?.nonce,cards,modules},
    {layout_result_id:results[1]?.nonce,release_sha256:results[1]?.release_sha256,visual_result_id:results[2]?.nonce,decision:"accept"},
  ][stage]};
  if (stage===0 && mode==="wrong-task") args.task_id="0".repeat(32);
  if (stage===0 && mode==="wrong-version") args.version=2;
  if (stage===1 && mode==="wrong-nonce") args.selling_point_result_id="0".repeat(32);
  return {role:"assistant",content:null,tool_calls:[{id:"dt-v5-"+key.task_id.slice(0,8)+"-"+(stage+1),
    type:"function",function:{name:order[stage],arguments:JSON.stringify(args)}}]};
}
async function inference(request, response) {
  const data=await body(request);
  assert.equal(data.model,"qwen-plus");
  assert.equal(data.stream,false);
  const {messages}=data;
  if (data.tools?.length===1 && data.tools[0].function.name==="dt_run_registered_selling_skill") {
    const {skill_binding:binding,product_facts}=JSON.parse(messages.find(message=>message.role==="user").content);
    const parent=[...sessions.values()].find(item=> item.key.task_id===binding.task_id);
    assert(parent);
    assert.equal(binding.target_version,1);
    assert.deepEqual(Object.keys(binding).sort(),["skill","skill_run_id","target_version","task_id"]);
    assert.equal(binding.skill,"ecommerce-detail-page-generator-zh");
    assert.match(binding.skill_run_id,id);
    assert(JSON.stringify(product_facts).includes(opening.facts[0]));
    assert(JSON.stringify(product_facts).includes(opening.facts[1]));
    const call={type:"function",id:"dt-v5-registered-"+binding.task_id.slice(0,8),
      function:{name:data.tools[0].function.name,arguments:JSON.stringify({
        task_id:binding.task_id,version:binding.target_version,skill_run_id:binding.skill_run_id,
        title:opening.facts[0],subtitle:opening.facts[1],
      })}};
    records.push({step:"registered_skill_request",task_id:binding.task_id,version:binding.target_version,
      model:data.model,skill:binding.skill,skill_run_id:binding.skill_run_id,call_id:call.id,auth:"absent"});
    return json(response,200,{choices:[{finish_reason:"tool_calls",message:{role:"assistant",content:null,tool_calls:[call]}}]});
  }
  if (messages[0].content.startsWith("D&T registered mall role")) {
    assert(!data.tools?.length);
    const entry=JSON.parse(messages.find(message=>message.role==="user").content);
    assert.deepEqual(Object.keys(entry).sort(),["binding","visual"]);
    const {binding,visual}=entry;
    assert.deepEqual(Object.keys(binding).sort(),["role_subsession_id","version"]);
    assert.equal(binding.version,1);
    assert.match(binding.role_subsession_id,id);
    const candidates=[...sessions.values()].filter(item=>item.issued.length===4 && item.results.length===3 && !item.roleRequested);
    assert.equal(candidates.length,1);
    const parent=candidates[0];
    parent.roleRequested=true;
    assert(visual && typeof visual==="object");
    for(const key of ["same_source","same_sku","same_release"]) assert.equal(visual[key],true);
    assert.deepEqual(Object.keys(visual).sort(),["detail","main","poster","same_release","same_sku","same_source"]);
    assert.deepEqual(visual.poster,[{size:[720,880],native_text_layers:2}]);
    assert.equal(visual.main.length,5);
    assert.equal(visual.detail.length,1);
    for(const card of visual.main) {
      assert.deepEqual(card.size,[1600,1600]);
      assert(card.native_text_layers>=2);
      assert.deepEqual(Object.keys(card).sort(),["native_text_layers","size"]);
    }
    assert.equal(visual.detail[0].size[0],750);
    assert(visual.detail[0].size[1]>750 && visual.detail[0].native_text_layers>=2);
    assert.deepEqual(Object.keys(visual.detail[0]).sort(),["native_text_layers","size"]);
    assert(!JSON.stringify(entry).includes(parent.key.task_id) && !JSON.stringify(entry).includes(parent.results[1].release_sha256));
    for (const message of messages) assert(!message.content.match(/data:image|(?:^|[\s"'(])(?:[A-Z]:[\\/](?:Users|Windows|Program Files)|\\\\[A-Za-z0-9_.-]+[\\])/i),"unexpected private path or image payload");
    records.push({step:"mall_role_request",model:data.model,auth:"absent",task_id:parent.key.task_id,...binding,visual});
    return json(response,200,{choices:[{finish_reason:"stop",message:{role:"assistant",
      content:JSON.stringify({binding,decision:"accept"})}}]});
  }
  assert.equal(data.tool_choice,"auto");
  assert.deepEqual(data.tools.map(tool=>tool.function.name),order);
  assert.equal(messages[0].role,"system");
  assert.equal(messages[1].role,"user");
  const input=JSON.parse(messages[1].content);
  assert.match(input.task_id,id);
  assert.match(input.session_id,id);
  assert.deepEqual(input,{...opening,task_id:input.task_id,session_id:input.session_id,version:1,original_image_stays_local:true});
  assert(!JSON.stringify(messages).match(/data:image|[A-Z]:[\\/]|\.png|\.psd/i));
  const key={task_id:input.task_id,version:input.version};
  let session=sessions.get(input.session_id);
  if (!session) {
    session={opening:messages.slice(0,2),tools:data.tools,key,mode:nextMode,issued:[],results:[]};
    sessions.set(input.session_id,session);
    nextMode=queue.shift() || "success";
  }
  assert.deepEqual(messages.slice(0,2),session.opening);
  assert.deepEqual(data.tools,session.tools);
  const stage=session.issued.length;
  assert.equal(messages.length,2+stage*2);
  for (let n=0;n<stage;n++) {
    assert.deepEqual(messages[2+n*2],session.issued[n]);
    const tool=messages[3+n*2];
    const call=session.issued[n].tool_calls[0];
    assert.equal(tool.role,"tool");
    assert.equal(tool.tool_call_id,call.id);
    const result=JSON.parse(tool.content);
    if (n<session.results.length) assert.deepEqual(result,session.results[n]);
    else {
      const ok=validResult(result,n,session);
      session.results.push(result);
      const fields=["skill","skill_sha256","copy_receipt_sha256","release_sha256","layout_skill_receipt_sha256",
        "dimensions_px","editable_native_text_layers","visual_receipt_sha256","receipt_task_id","receipt_sha256","same_sku_v1"];
      records.push({step:"tool_result",task_id:key.task_id,session_id:input.session_id,version:key.version,
        call_id:call.id,tool:order[n],ok,...Object.fromEntries(fields.filter(k=>k in result).map(k=>[k,result[k]]))});
      if (!ok) return json(response,200,{choices:[{finish_reason:"stop",message:{role:"assistant",content:"bounded failure"}}]});
    }
  }
  const reply=modelMessage(session,stage);
  if (reply.tool_calls) session.issued.push(reply);
  const row={step:reply.tool_calls?"tool_call":stage===order.length?"acknowledgement":"ordinary_text_only",
    task_id:key.task_id,session_id:input.session_id,version:key.version,model:data.model,mode:session.mode,
    call_id:reply.tool_calls?.[0].id,tool:reply.tool_calls?.[0].function.name,auth:"absent",
    ...(stage===0 && reply.tool_calls ? {proposal:{title:opening.facts[1],subtitle:opening.facts[0]}} : {})};
  const modelReply={id:"chatcmpl-dt-chain-qa",object:"chat.completion",model:data.model,
    choices:[{index:0,finish_reason:reply.tool_calls?"tool_calls":"stop",message:reply}]};
  if (stage===order.length) {
    // Answered at once (the v5 browser run held it for a control request).
    records.push({...row,step:"acknowledgement_pending",receipt_task_id:session.results.at(-1).receipt_task_id});
  }
  records.push(row);
  return json(response,200,modelReply);
}
if (require.main===module) {
const server=http.createServer(async (request,response)=>{
  if (request.socket.remoteAddress!=="127.0.0.1" || request.headers.host!==host) return json(response,403,{});
  const url=new URL(request.url,origin);
  try {
    assert(!request.headers.authorization && !request.headers["x-api-key"]);
    if (request.method==="GET" && url.pathname==="/__dt_chain_qa__") return json(response,200,{tag,records});
    if (request.method==="POST" && url.pathname==="/__dt_chain_qa__/mode"
        && request.headers["x-dt-qa-control"]===tag && modes.includes(url.searchParams.get("value"))) {
      nextMode=url.searchParams.get("value");
      return json(response,200,{nextMode});
    }
    if (request.method==="POST" && url.pathname==="/__dt_chain_qa__/ack"
        && request.headers["x-dt-qa-control"]===tag) {
      const key=url.searchParams.get("task");
      const release=waitingAcknowledgements.get(key);
      if(!release)return json(response,404,{});
      waitingAcknowledgements.delete(key);
      release();
      return json(response,200,{released:true});
    }
    if (request.method==="GET" && url.pathname==="/api/v1/models") {
      records.push({step:"catalog",auth:"absent"});
      return json(response,200,{request_id:"dt-v5-catalog",success:true,output:{page_no:1,page_size:20,total:catalog.length,models:catalog}});
    }
    if (request.method==="GET" && url.pathname==="/compatible-mode/v1/models") {
      return json(response,200,{object:"list",data:compatibleCatalog});
    }
    if (request.method==="POST" && url.pathname==="/compatible-mode/v1/chat/completions") return await inference(request,response);
    return json(response,404,{});
  } catch(error) {
    records.push({step:"fixture_mismatch",message:String(error.message).split("\n")[0]});
    return json(response,400,{error:{code:"fixture_shape_mismatch"}});
  }
});
server.listen(port,"127.0.0.1",()=>{
  port=server.address().port;
  host="127.0.0.1:"+port;
  origin="http://"+host;
  process.stdout.write(tag+" "+port+"\n");
});
}
module.exports={opening,tag,order};

