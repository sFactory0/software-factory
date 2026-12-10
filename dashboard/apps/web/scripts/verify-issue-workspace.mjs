import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {createServer} from 'node:net';
import {createWriteStream} from 'node:fs';
import {readFile,mkdir,mkdtemp,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {browser,until} from './cdp-browser.mjs';

const option=(name)=>{const i=process.argv.indexOf(name);if(i<0)return null;if(!process.argv[i+1]||process.argv[i+1].startsWith('--'))throw new Error('Missing '+name+' value');return process.argv[i+1];};
const repo=fileURLToPath(new URL('../../../../',import.meta.url)).replace(/\/$/,'');
const temporary=await mkdtemp(join(tmpdir(),'factory-issue-workspace-'));
const output=option('--screenshots')?resolve(option('--screenshots')):join(temporary,'screenshots');
const nextEnvPath=repo+'/dashboard/apps/web/next-env.d.ts';
const originalNextEnv=await readFile(nextEnvPath);
await mkdir(output,{recursive:true});
const reservation=createServer();reservation.listen(0,'127.0.0.1');await once(reservation,'listening');
const port=reservation.address().port;await new Promise(resolve=>reservation.close(resolve));
const log=createWriteStream(join(temporary,'next.log'));
await once(log,'open');
const server=spawn(process.execPath,[repo+'/dashboard/apps/web/node_modules/next/dist/bin/next','dev','--hostname','127.0.0.1','--port',String(port)],{
  cwd:repo+'/dashboard/apps/web',detached:true,
  env:{PATH:process.env.PATH,HOME:process.env.HOME,NODE_ENV:'development',NEXT_TELEMETRY_DISABLED:'1',
    WEB_UI_USERNAME:'ui-fixture',WEB_UI_PASSWORD:'synthetic-ui-fixture',SANDBOX_CONTROL_PLANE_URL:'http://127.0.0.1:9',APPS_BASE_DOMAIN:'example.test'},
  stdio:['ignore',log,log],
});
let b;
const calls=[];
const issueFor=(number,repoName)=>({
  repo:repoName,number,
  title:number===12?'Add a verification workspace':number===5?'Closed prerequisite':number===7?'External dependency':'Issue',
  body:number===12
    ?'## Verification\n\nThis Issue needs an **internal** page with a [link](https://example.test).\n\n- Reads only this Issue\n- Keeps the graph snapshot'
    :number===5?'The prerequisite was closed after the dependency was recorded.':'Context from another repository.',
  state:number===5?'closed':'open',
  labels:number===12?['ready-for-agent','dashboard']:number===5?['historical']:['context'],
  url:`https://github.com/${repoName}/issues/${number}`,
  updated_at:'2026-12-06T12:00:00Z',
  fingerprint:`fingerprint-${repoName}-${number}`,
  blocked_by:number===12?[{repo:'org/repo',number:5,title:'Closed prerequisite',url:'https://github.com/org/repo/issues/5',state:'closed'}]:[],
  blocking:number===12?[{repo:'org/other',number:7,title:'External dependency',url:'https://github.com/org/other/issues/7',state:'open'}]:[],
  dependencies_known:true,dependency_error:null,fetched_at:'2026-12-07T01:02:03Z',
});
let verificationSession=null;
let verificationPolls=0;
let verificationPending=null;
let issueOverride=null;
const reviewedActionPosts=[];
let implementationRun=null;
let implementationPolls=0;
let implementationAnswered=false;
let commentConfirmed=false;
const implementationQuestion={
  id:'req-1',question_id:'scope',question:'Keep the legacy route in this implementation?',
  header:'Implementation decision',state:'pending',required:true,
  options:[{label:'Keep it',description:'Leave the current route in place.'}],
};
const implementationRunFor=(status='queued',patch={})=>({
  id:'run-impl-1',task_id:'task',task_revision:1,source:'manual',status,
  started_at:'2026-12-07T04:00:00Z',finished_at:null,deadline_at:'2026-12-07T05:30:00Z',
  error:null,summary:null,pr_url:null,pending_inputs:[],input_answers:[],
  awaiting_input_since:null,remaining_seconds:3600,continue_pending:false,
  logs:['Run queued','Run preparing','Run running'],
  orchestration:{
    orchestrator:{thread_id:'orchestrator',status:'running',model:'gpt-6.2-sol',provider:'codex',title:'Implement the Issue'},
    plan:{subtasks:[{id:'route',title:'Update the internal route',phase:'implement',depends_on:[]}]},
    subtasks:[{id:'child-route',title:'Update the internal route',status:'running',phase:'implement',role:'Subagent',provider:'claude',model:'claude-opus-5-5',thread_id:'child-route',duration:'1m',depends_on:[],summary:'Editing the route and tests.'}],
    events:[{at:'2026-12-07T04:00:00Z',kind:'spawn',actor:'Orchestrator',text:'Implementation plan published.'}],
  },
  orchestrator:{provider:'codex',sign_in_id:'sign-in-codex',model:'gpt-6.2-sol',options:{reasoningEffort:'low'}},
  subagent:{provider:'claude',sign_in_id:'sign-in-claude',model:'claude-opus-5-5',options:{effort:'high'}},
  issue_authorized:true,source_session_id:'a'.repeat(32),...patch,
});
const automationModels=[
  {provider:'codex',model:'gpt-6.2-sol',label:'Codex · GPT-6.2 Sol',option_key:'reasoningEffort',options:['low','medium','high'],default_option:'low'},
  {provider:'claude',model:'claude-opus-5-5',label:'Claude · Opus 5.5',option_key:'effort',options:['low','medium','high'],default_option:'medium'},
];
const advanceImplementation=()=>{
  if(!implementationRun)return;
  const status=implementationRun.status;
  if(status==='queued')implementationRun={...implementationRun,status:'preparing'};
  else if(status==='preparing')implementationRun={...implementationRun,status:'running'};
  else if(status==='running'){
    if(!implementationAnswered&&implementationPolls>=2){
      implementationRun={...implementationRun,status:'awaiting_input',pending_inputs:[implementationQuestion],awaiting_input_since:'2026-12-07T04:01:00Z'};
    }else if(implementationAnswered){
      implementationRun={...implementationRun,status:'checking'};
    }
  }
  else if(status==='checking')implementationRun={...implementationRun,status:'publishing'};
  else if(status==='publishing'){
    if(commentConfirmed){
      implementationRun={...implementationRun,status:'completed',finished_at:'2026-12-07T04:05:00Z',
        summary:'Published the reviewed implementation.',pr_url:'https://github.com/org/repo/pull/30',
        comment_state:'commented',comment_url:'https://github.com/org/repo/issues/12#issuecomment-501',
        verification:[{command:['pytest','-q'],exit_code:0},{command:['pnpm','lint'],exit_code:0}],
        error:null,failed_stage:null};
    }else{
      implementationRun={...implementationRun,status:'partial',finished_at:'2026-12-07T04:05:00Z',
        summary:'Published the reviewed implementation.',pr_url:'https://github.com/org/repo/pull/30',
        comment_state:'needs_verification',failed_stage:'commenting',
        verification:[{command:['pytest','-q'],exit_code:0}],
        error:'The pull request was published, but the Issue completion comment was not confirmed.'};
    }
  }
  implementationPolls+=1;
};
const findingsFor=(summary,questions=[],extra={})=>({
  recommendation:extra.recommendation??'valid',summary,
  evidence:[
    {file:'dashboard/apps/web/app/automations/issues/[number]/page.tsx',lines:'1-16',code:'return <IssueWorkspacePage repo={repo} number={number} />;',note:'The internal Issue route already exists.'},
    {file:'dashboard/apps/web/components/issue-workspace-page.tsx',lines:'80-120',note:'The page loads only the selected Issue and its retained graph.'},
  ],
  proposed_title:extra.proposed_title??null,proposed_body:extra.proposed_body??null,
  close_comment:extra.close_comment??null,questions,
});
const questionFor=(round,index,text,recommended)=>({
  id:`r${round}-${index}`,round,text,recommended_answer:recommended,state:'pending',answer:null,
});
const roundQuestions={
  1:[
    questionFor(1,1,'Should the old internal route be removed?','Yes, remove it in the update'),
    questionFor(1,2,'Keep the legacy redirect for one release?','Yes, keep it for one release'),
  ],
  2:[questionFor(2,1,'Keep the regression test for round history?','Yes, keep the test')],
};
const reviewedCloseComment='The verification workflow is complete; close after the reviewed update is recorded.';
const reviewedTitle='Add reviewed verification actions';
const reviewedBody='## Verification\n\nThis Issue records the reviewed Close and Update actions.';
const actionFindings=summary=>findingsFor(summary,[],{
  recommendation:'update',
  close_comment:reviewedCloseComment,
  proposed_title:reviewedTitle,
  proposed_body:reviewedBody,
});
const roundFor=(index,state='awaiting',questions=roundQuestions[index])=>({
  index,state,questions,
  findings:findingsFor(`Findings that opened round ${index}.`),
  created_at:'2026-12-07T02:00:00Z',
  submitted_at:state==='submitted'?'2026-12-07T02:10:00Z':null,
});
const verificationSessionFor=(status='queued',patch={})=>({
  id:'a'.repeat(32),repo:'org/repo',number:12,state:status,
  issue_version:{title:'Add a verification workspace',body:'## Verification\n\nThis Issue needs an **internal** page with a [link](https://example.test).',labels:['ready-for-agent','dashboard'],fingerprint:'fingerprint-org/repo-12',updated_at:'2026-12-06T12:00:00Z'},
  baseline:{ref:'refs/heads/main',commit:'abcdef1234567890abcdef1234567890abcdef12',verified_at:'2026-12-07T02:03:04Z'},
  model:{provider:'codex',sign_in_id:'sign-in-codex',model:'gpt-6.2-sol',options:{reasoningEffort:'low'}},
  findings:null,questions:[],rounds:[],operator_questions:[],
  image_digest:'sha256:'+'a'.repeat(64),
  error:null,failure_stage:null,
  continue_pending:false,pending_round:null,pending_question_id:null,
  created_at:'2026-12-07T01:00:00Z',updated_at:'2026-12-07T01:00:00Z',
  claimed_at:status==='queued'?null:'2026-12-07T01:00:01Z',
  verified_at:null,finished_at:null,deadline_at:'2026-12-07T02:30:00Z',
  ...patch,
});
const awaitingRoundOne=()=>verificationSessionFor('awaiting_answers',{
  findings:findingsFor('A decision is needed before the assessment can finish.',roundQuestions[1]),
  questions:roundQuestions[1],rounds:[roundFor(1)],
});
const submitRound=(session,body)=>{
  const answered=(body.answers??[]).map(answer=>{
    const question=roundQuestions[body.round].find(row=>row.id===answer.question_id);
    return {...question,state:'answered',answer:{mode:answer.mode,text:answer.mode==='yes'?question.recommended_answer:answer.custom_answer}};
  });
  return session.rounds.map(row=>row.index===body.round
    ?{...row,state:'submitted',submitted_at:'2026-12-07T02:10:00Z',questions:answered}
    :row);
};
const settleContinuation=()=>{
  const pending=verificationPending;
  verificationPending=null;
  if(!pending)return;
  if(pending.kind==='question'){
    verificationSession={...verificationSession,state:'ready',continue_pending:false,pending_question_id:null,
      findings:actionFindings('The operator question is answered.'),finished_at:'2026-12-07T03:00:00Z',
      operator_questions:verificationSession.operator_questions.map(row=>row.state==='queued'
        ?{...row,state:'answered',reply:'Yes, the regression test covers this round.',answered_at:'2026-12-07T03:00:00Z'}
        :row)};
    return;
  }
  if(pending.round===1){
    const first=verificationSession.rounds.find(row=>row.index===1);
    verificationSession=verificationSessionFor('awaiting_answers',{
      rounds:[first,roundFor(2)],questions:roundQuestions[2],
      findings:findingsFor('One more decision is needed before the assessment can finish.',roundQuestions[2]),
    });
    return;
  }
  verificationSession=verificationSessionFor('ready',{
    rounds:verificationSession.rounds,
    findings:actionFindings('The answers confirm the current implementation.'),
    verified_at:'2026-12-07T03:00:00Z',finished_at:'2026-12-07T03:00:00Z',remaining_seconds:4200,
  });
};
const graph={
  repo:'org/repo',
  nodes:[
    {key:'org/repo#12',repo:'org/repo',number:12,title:'Add a verification workspace',url:'https://github.com/org/repo/issues/12',state:'open',ready:true,blocked:false,context:false,in_cycle:false},
    {key:'org/repo#5',repo:'org/repo',number:5,title:'Closed prerequisite',url:'https://github.com/org/repo/issues/5',state:'closed',ready:false,blocked:false,context:true,in_cycle:false},
    {key:'org/other#7',repo:'org/other',number:7,title:'External dependency',url:'https://github.com/org/other/issues/7',state:'open',ready:false,blocked:false,context:true,in_cycle:false},
  ],
  edges:[
    {blocker:'org/repo#5',dependent:'org/repo#12',in_cycle:false},
    {blocker:'org/other#7',dependent:'org/repo#12',in_cycle:false},
  ],
  cycles:[],
  mermaid:[
    'flowchart LR',
    '  n0["#12 Add a verification workspace<br/><small>ready-for-agent - no open blockers</small>"]',
    '  n1["#5 Closed prerequisite<br/><small>context - closed</small>"]',
    '  n2["#7 External dependency<br/><small>context - org/other</small>"]',
    '  n1 --> n0',
    '  n2 --> n0',
    '  classDef context stroke-dasharray: 5 5,fill:#f8fafc,stroke:#94a3b8,color:#475569;',
    '  class n1,n2 context',
    '  click n0 "/automations/issues/12?repo=org%2Frepo" "Open Issue #12" _self',
    '  click n1 "/automations/issues/5?repo=org%2Frepo" "Open Issue #5" _self',
    '  click n2 "/automations/issues/7?repo=org%2Fother" "Open Issue #7" _self',
  ].join('\n'),
  open_issues:1,
  issues:[
    {number:12,title:'Add a verification workspace',state:'open',labels:['ready-for-agent','dashboard'],updated_at:'2026-12-06T12:00:00Z',url:'https://github.com/org/repo/issues/12',ready:true,blocked:false,in_cycle:false},
  ],
  refreshed_at:'2026-12-01T12:00:00Z',
};
const issueCalls=()=>calls.filter(c=>c.path==='/api/issue-workspace/issue').length;
const graphReads=()=>calls.filter(c=>c.path==='/api/automation-issue-graph').length;
const graphRefreshes=()=>calls.filter(c=>c.path==='/api/automation-issue-graph/refresh').length;
const inboxFetches=()=>calls.filter(c=>c.path==='/api/automation-issues').length;
try {
  await until(async()=>{try{return (await fetch(`http://127.0.0.1:${port}/api/health`)).ok;}catch{return false;}},'Next dev server',30000);
  b=await browser(option('--browser') ?? 'chromium');
  await b.call('Network.enable');
  await b.call('Network.setExtraHTTPHeaders',{headers:{Authorization:'Basic '+Buffer.from('ui-fixture:synthetic-ui-fixture').toString('base64')}});
  b.on('Fetch.requestPaused',async event=>{
    const url=new URL(event.request.url),method=event.request.method;
    calls.push({path:url.pathname,method,query:url.search});
    let status=200,result;
    if(url.pathname==='/api/settings') result={writing_model:'fixture',default_repository:null,org:'org',work_on_issues_template:'',work_on_issues_default:'',issue_improvement_prompt:'',issue_improvement_default:'',updated_at:null,options:[]};
    else if(url.pathname==='/api/github/repos') result={org:'org',refreshed_at:'2026-12-01T00:00:00Z',repos:[
      {full_name:'org/repo',name:'repo',owner:'org',private:false,default_branch:'main',description:null,updated_at:null,html_url:null},
      {full_name:'org/other',name:'other',owner:'org',private:false,default_branch:'main',description:null,updated_at:null,html_url:null},
    ]};
    else if(url.pathname==='/api/automation-issue-snapshot'&&method==='GET') result={repo:'org/repo',snapshot:url.searchParams.get('repo')==='org/repo'?graph:null};
    else if(url.pathname==='/api/automation-issue-snapshot/refresh') {status=500;result={detail:'The synthetic Issues snapshot must not refresh from the Issue page.'};}
    else if(url.pathname==='/api/automation-issue-graph'&&method==='GET') result={repo:'org/repo',graph:url.searchParams.get('repo')==='org/repo'?graph:null};
    else if(url.pathname==='/api/automation-issue-graph/refresh') {status=500;result={detail:'The synthetic graph must not refresh from the issue page.'};}
    else if(url.pathname==='/api/automation-issue-graph') {status=500;result={detail:'The synthetic graph must not refresh from the issue page.'};}
    else if(url.pathname==='/api/automation-repository-settings') result={repo:url.searchParams.get('repo')??'org/repo',settings:null};
    else if(url.pathname==='/api/opencode-admin') result={sign_in:null};
    else if(url.pathname==='/api/issue-workspace/sessions'&&method==='GET') result=(verificationSession&&url.searchParams.get('repo')==='org/repo'&&Number(url.searchParams.get('number'))===12)?verificationSession:null;
    else if(url.pathname==='/api/issue-workspace/sessions'&&method==='POST') {
      const body=JSON.parse(event.request.postData??'{}');
      verificationSession=verificationSessionFor('queued',{id:verificationSession?'b'.repeat(32):'a'.repeat(32),model:body.model});
      verificationPolls=0;verificationPending=null;implementationRun=null;implementationAnswered=false;
      result=verificationSession;
    }
    else if(url.pathname.startsWith('/api/issue-workspace/sessions/')&&url.pathname.endsWith('/actions')) {
      const body=JSON.parse(event.request.postData??'{}');
      reviewedActionPosts.push(body);
      const baseIssue=issueOverride??issueFor(12,'org/repo');
      if(body.action==='update'){
        const receipt={id:'receipt-update',session_id:verificationSession.id,action:'update',reviewed_version:body.expected_version,
          state:'update_applied',payload:{...(body.title!==undefined?{title:body.title}:{}),...(body.body!==undefined?{body:body.body}:{})},
          marker:null,detail:'the reviewed title/body are confirmed on the Issue',
          created_at:'2026-12-07T04:00:00Z',updated_at:'2026-12-07T04:00:00Z'};
        issueOverride={...baseIssue,title:body.title??baseIssue.title,body:body.body??baseIssue.body};
        verificationSession={...verificationSession,action_receipts:[receipt]};
        result={action:'update',receipt,applied:true,partial:false,message:'The reviewed Issue title/body were applied.'};
      } else if(verificationSession.action_receipts?.some(row=>row.state==='update_applied')){
        const reason='The Issue changed since this verification session reviewed it. Start a new verification session and review refreshed findings.';
        verificationSession={...verificationSession,stale:true,stale_reason:reason,
          reviewed_actions:{...(verificationSession.reviewed_actions??{}),stale:true,stale_reason:reason}};
        status=409;result={detail:reason};
      } else {
        const receipt={id:'receipt-close',session_id:verificationSession.id,action:'close',reviewed_version:body.expected_version,
          state:'closed',payload:{comment:body.comment},marker:null,detail:'closing comment posted and the Issue is closed',
          created_at:'2026-12-07T04:00:00Z',updated_at:'2026-12-07T04:00:00Z'};
        issueOverride={...baseIssue,state:'closed'};
        verificationSession={...verificationSession,action_receipts:[receipt]};
        result={action:'close',receipt,applied:true,partial:false,message:'Issue closed with the reviewed explanation.'};
      }
    }
    else if(url.pathname.startsWith('/api/issue-workspace/sessions/')&&url.pathname.endsWith('/implement')) {
      const body=JSON.parse(event.request.postData??'{}');
      implementationPolls=0;implementationAnswered=false;commentConfirmed=false;
      implementationRun=implementationRunFor('queued',{
        orchestrator:body.orchestrator,subagent:body.subagent,
        logs:[`Operator brief: ${body.brief||'(none)'}`],
      });
      verificationSession={...verificationSession,state:'implementing',run_id:implementationRun.id};
      result={session:verificationSession,run:implementationRun,publication:null};
    }
    else if(url.pathname==='/api/automation-runs/run-impl-1/answer') {
      const body=JSON.parse(event.request.postData??'{}');
      implementationAnswered=true;
      implementationRun={...implementationRun,status:'queued',pending_inputs:[],
        input_answers:[{request_id:body.request_id,answers:body.answers,answered_at:'2026-12-07T04:03:00Z'}],
        awaiting_input_since:null,logs:[...implementationRun.logs,'Run queued after the operator answer']};
      result=implementationRun;
    }
    else if(url.pathname.startsWith('/api/issue-workspace/sessions/')&&url.pathname.endsWith('/answers')) {
      const body=JSON.parse(event.request.postData??'{}');
      verificationSession={...verificationSession,state:'queued',rounds:submitRound(verificationSession,body),
        continue_pending:true,pending_round:body.round,questions:[],finished_at:null};
      verificationPending={kind:'answers',round:body.round};
      result=verificationSession;
    }
    else if(url.pathname.startsWith('/api/issue-workspace/sessions/')&&url.pathname.endsWith('/questions')) {
      const body=JSON.parse(event.request.postData??'{}');
      const question={id:'op-1',text:body.text,state:'queued',reply:null,asked_at:'2026-12-07T02:30:00Z',answered_at:null};
      verificationSession={...verificationSession,state:'queued',continue_pending:true,pending_question_id:question.id,
        operator_questions:[...verificationSession.operator_questions,question],finished_at:null};
      verificationPending={kind:'question'};
      result=verificationSession;
    }
    else if(url.pathname==='/api/automation-runs/run-impl-1/resume') {
      commentConfirmed=true;
      implementationRun={...implementationRun,status:'completed',finished_at:'2026-12-07T04:06:00Z',
        error:null,failed_stage:null,comment_state:'commented',
        comment_url:'https://github.com/org/repo/issues/12#issuecomment-501'};
      verificationSession={...verificationSession,state:'completed',run_id:implementationRun.id};
      result=implementationRun;
    }
    else if(url.pathname.startsWith('/api/issue-workspace/sessions/')&&url.pathname.endsWith('/progress')) {
      if(implementationRun){
        advanceImplementation();
        const runState=implementationRun.status==='completed'?'completed'
          :implementationRun.status==='partial'?'partial'
          :implementationRun.status==='checking'?'checking'
          :implementationRun.status==='publishing'?'publishing':'implementing';
        verificationSession={...verificationSession,state:runState,run_id:implementationRun.id};
        result={session:verificationSession,run:implementationRun,
          publication:implementationRun.status==='completed'
            ?{state:'published',pr_url:implementationRun.pr_url,comment_state:'commented',comment_url:implementationRun.comment_url}
            :implementationRun.status==='partial'
              ?{state:'published',pr_url:implementationRun.pr_url,comment_state:'needs_verification'}
              :null};
      }else{
        if(verificationPending){
          if(verificationSession.state==='queued')verificationSession={...verificationSession,state:'verifying'};
          else{settleContinuation();verificationPolls=0;}
        }
        else if(verificationSession.state==='queued')verificationSession={...verificationSession,state:'verifying'};
        else if(verificationSession.state==='verifying'){
          verificationPolls+=1;
          if(verificationPolls>=3)verificationSession=awaitingRoundOne();
        }
        result={session:verificationSession,run:null,publication:null};
      }
    }
    else if(url.pathname.startsWith('/api/issue-workspace/sessions/')) result=verificationSession;
    else if(url.pathname==='/api/issue-workspace/issue') {
      const number=Number(url.searchParams.get('number')),repoName=url.searchParams.get('repo');
      if(number===404){status=404;result={detail:`Issue #404 was not found in ${repoName}.`};}
      else if(number===403){status=403;result={detail:`GitHub did not allow reading Issue #403 in ${repoName}.`};}
      else result=(number===12&&issueOverride)?issueOverride:issueFor(number,repoName);
    }
    else if(url.pathname==='/api/automations') result={tasks:[],runs:[],next_runs:{},models:automationModels};
    else if(url.pathname==='/api/automations/credentials') result={credentials:[]};
    else if(url.pathname==='/api/host-sign-ins') result={sign_ins:[
      {id:'sign-in-codex',name:'Codex Fixture',provider:'codex',ready:true,account:'fixture@example.test',busy:false,detail:null},
      {id:'sign-in-claude',name:'Claude Fixture',provider:'claude',ready:true,account:'claude@example.test',busy:false,detail:null},
    ]};
    else if(url.pathname==='/api/antigravity-admin') result={accounts:[]};
    else if(url.pathname==='/api/host-config') result={settings:[],credentials:[]};
    else if(url.pathname==='/api/host-config/tools') result={tools:[],available:false};
    else if(url.pathname==='/api/decisions') result={decisions:[]};
    else {status=503;result={detail:'Unavailable in isolated browser verification.'};}
    try {
      await b.call('Fetch.fulfillRequest',{requestId:event.requestId,responseCode:status,responseHeaders:[{name:'content-type',value:'application/json'}],body:Buffer.from(JSON.stringify(result)).toString('base64')});
    } catch(error) {
      if(!error.message.includes('Invalid InterceptionId')) throw error;
    }
  });
  await b.call('Fetch.enable',{patterns:[{urlPattern:'*/api/*',requestStage:'Request'}]});
  const navigate=async path=>{
    await b.call('Page.navigate',{url:`http://127.0.0.1:${port}${path}`});
    await until(()=>b.evaluate(`location.pathname===${JSON.stringify(path.split('?')[0])}`),'navigation to '+path,40000);
  };
  const captured=[];
  const capture=async(name,{mobile=false,selector=null}={})=>{
    const [width,height]=mobile?[390,844]:[1440,1000];
    await b.call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile});
    await b.evaluate(`(()=>{scrollTo({top:0,left:0,behavior:'instant'});document.querySelectorAll('nextjs-portal').forEach(el=>el.style.display='none');})()`);
    await b.evaluate(`new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))`);
    let clip;
    if(selector) clip=await b.evaluate(`(()=>{const r=document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect();return {x:r.x+scrollX,y:r.y+scrollY,width:Math.min(r.width,${width}),height:Math.min(r.height,${height}),scale:1};})()`);
    const file=`${output}/${name}.png`;
    await b.screenshot(file,clip);
    captured.push(file);
    return file;
  };
  const text=async value=>b.evaluate(`document.body.innerText.includes(${JSON.stringify(value)})`);
  const pathIs=async path=>{try{return await b.evaluate(`location.pathname===${JSON.stringify(path)}`);}catch{return false;}};

  await navigate('/automations?repo=org%2Frepo');
  await until(()=>b.evaluate(`[...document.querySelectorAll('[role=tab]')].some(t=>t.textContent.includes('Dependencies'))`),'Issues view tabs',40000);
  await until(()=>b.evaluate(`[...document.querySelectorAll('select')].some(s=>s.value==='org/repo')`),'repository seeded from query',40000);
  await until(()=>text('Snapshot refreshed Dec 1, 2026'),'retained Issues snapshot loaded',40000);
  await capture('issues-list-desktop');
  await capture('issues-list-mobile',{mobile:true});
  await b.call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await b.evaluate(`[...document.querySelectorAll('[role=tab]')].find(t=>t.textContent.includes('Dependencies')).click()`);
  await until(()=>b.evaluate(`Boolean(document.querySelector('svg a[href*="/automations/issues/12"]'))`),'internal SVG anchor',40000);
  await until(()=>b.evaluate(`[...document.querySelectorAll('select')].some(s=>s.value==='org/repo')`),'repository seeded from query');
  await capture('graph-desktop');
  await capture('graph-mobile',{mobile:true});
  await b.call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await b.evaluate(`document.querySelector('svg a[href*="/automations/issues/12"]').scrollIntoView({block:'center'})`);
  await b.evaluate(`new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))`);
  const anchorState=await b.evaluate(`(()=>{
    const a=document.querySelector('svg a[href*="/automations/issues/12"]');
    a.focus();
    return {href:a.getAttribute('href'),target:a.getAttribute('target'),tabindex:a.getAttribute('tabindex'),focused:document.activeElement===a};
  })()`);
  assert.equal(anchorState.href,'/automations/issues/12?repo=org%2Frepo');
  assert.equal(anchorState.target,'_self');
  assert.equal(anchorState.tabindex,'0');
  assert.equal(anchorState.focused,true,'SVG anchor is keyboard focusable');
  const nodeList=await b.evaluate(`(()=>{const nav=document.querySelector('nav[aria-label="Issue graph navigation"]');return Boolean(nav&&nav.querySelector('a[href="/automations/issues/7?repo=org%2Fother"]'));})()`);
  assert.equal(nodeList,true,'accessible node list covers external context');
  await b.call('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,nativeVirtualKeyCode:13});
  await b.call('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,nativeVirtualKeyCode:13});
  await until(()=>pathIs('/automations/issues/12'),'SVG node navigates with the keyboard',40000);
  await until(()=>b.evaluate(`document.body.innerText.includes('Add a verification workspace')`),'issue page rendered after keyboard activation',40000);
  await b.evaluate(`(()=>{const a=[...document.querySelectorAll('a')].find(a=>a.textContent.includes('Back to Issues'));a.click();})()`);
  await until(()=>pathIs('/automations'),'Back to Issues after keyboard activation');
  await until(()=>b.evaluate(`[...document.querySelectorAll('select')].some(s=>s.value==='org/repo')`),'Back to Issues restores repository for mouse activation',40000);
  await b.evaluate(`[...document.querySelectorAll('[role=tab]')].find(t=>t.textContent.includes('Dependencies')).click()`);
  await until(()=>b.evaluate(`Boolean(document.querySelector('svg a[href*="/automations/issues/12"]'))`),'Issues snapshot restored for mouse activation',40000);
  await b.call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await b.evaluate(`(()=>{const a=document.querySelector('svg a[href*="/automations/issues/12"]');a.scrollIntoView({block:'center'});return new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));})()`);
  const rect=await b.evaluate(`(()=>{const r=document.querySelector('svg a[href*="/automations/issues/12"]').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await b.call('Input.dispatchMouseEvent',{type:'mousePressed',x:rect.x,y:rect.y,button:'left',clickCount:1});
  await b.call('Input.dispatchMouseEvent',{type:'mouseReleased',x:rect.x,y:rect.y,button:'left',clickCount:1});
  await until(()=>pathIs('/automations/issues/12'),'SVG node navigates internally',40000);
  await until(()=>text('Add a verification workspace'),'issue page rendered after SVG click',40000);
  assert.equal(await b.evaluate(`new URLSearchParams(location.search).get('repo')`),'org/repo');
  assert.equal(await text('Issue read:'),true);
  assert.equal(await text('Issues snapshot:'),true);
  assert.equal(await text('Blocked by'),true);
  assert.equal(await text('Blocking'),true);
  assert.equal(await text('Open on GitHub'),true);
  await capture('issue-desktop',{selector:'main'});
  await capture('issue-mobile',{mobile:true,selector:'main'});
  await until(()=>b.evaluate(`[...document.querySelectorAll('select')].some(s=>s.value==='sign-in-codex')`),'verification Sign-in is selectable',40000);
  assert.equal(await text('Review issue'),true);
  await b.evaluate(`[...document.querySelectorAll('button')].find(b=>b.textContent.includes('Review issue')).click()`);
  await until(()=>text('Verifying'),'verification session reports verifying',40000);
  await capture('verification-starting-desktop',{selector:'main'});
  await until(()=>text('Round 1 questions'),'verification round one asks for answers',40000);
  assert.equal(await text('Should the old internal route be removed?'),true);
  assert.equal(await text('Recommended answer: Yes, remove it in the update'),true);
  assert.equal(await text('Custom Answer'),true);
  const clickRadio=async(questionId,index)=>b.evaluate(`document.querySelectorAll('input[name="answer-${questionId}"]')[${index}].click()`);
  const clickButton=async label=>b.evaluate(`[...document.querySelectorAll('button')].find(b=>b.textContent.includes(${JSON.stringify(label)})).click()`);
  const setField=async(selector,value)=>b.evaluate(`(()=>{const el=document.querySelector(${JSON.stringify(selector)});const setter=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set;setter.call(el,${JSON.stringify(value)});el.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  const setSelect=async(label,value)=>b.evaluate(`(()=>{const el=document.querySelector('select[aria-label=${JSON.stringify(label)}]');const setter=Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set;setter.call(el,${JSON.stringify(value)});el.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  const startImplementationDisabled=async()=>b.evaluate(`[...document.querySelectorAll('button')].find(b=>b.textContent.includes('Start implementation')).disabled`);
  const implementationPosts=()=>calls.filter(c=>c.method==='POST'&&c.path.endsWith('/implement')).length;
  const implementationAnswers=()=>calls.filter(c=>c.method==='POST'&&c.path==='/api/automation-runs/run-impl-1/answer').length;
  const progressReads=()=>calls.filter(c=>c.method==='GET'&&c.path.endsWith('/progress')).length;
  const submitDisabled=async()=>b.evaluate(`[...document.querySelectorAll('button')].find(b=>b.textContent.includes('Submit answers')).disabled`);
  assert.equal(await submitDisabled(),true,'Submit is disabled before any answer');
  await capture('verification-round1-desktop',{selector:'section[aria-label="Question round 1 answers"]'});
  await capture('verification-round1-mobile',{mobile:true,selector:'section[aria-label="Question round 1 answers"]'});
  await clickRadio('r1-1',0);
  assert.equal(await submitDisabled(),true,'Submit stays disabled until every question is answered');
  await clickRadio('r1-2',1);
  await setField('textarea[aria-label="Custom answer for r1-2"]','No, keep the legacy redirect permanently.');
  assert.equal(await submitDisabled(),false,'Submit enables after every question has an answer');
  await clickButton('Submit answers');
  await until(()=>text('Round 2 questions'),'submission opens the next round in the same session',40000);
  assert.equal(await text('Question history'),true);
  assert.equal(await text('Yes, remove it in the update'),true);
  assert.equal(await text('No, keep the legacy redirect permanently.'),true);
  const verificationPosts=()=>calls.filter(c=>c.method==='POST'&&c.path==='/api/issue-workspace/sessions').length;
  const answerPosts=()=>calls.filter(c=>c.method==='POST'&&c.path.endsWith('/answers')).length;
  const questionPosts=()=>calls.filter(c=>c.method==='POST'&&c.path.endsWith('/questions')).length;
  const actionPosts=()=>calls.filter(c=>c.method==='POST'&&c.path.endsWith('/actions')).length;
  assert.equal(verificationPosts(),1,'starting verification posts exactly one session');
  assert.equal(answerPosts(),1,'one round submission posts once');
  const sessionReads=()=>calls.filter(c=>c.method==='GET'&&c.path==='/api/issue-workspace/sessions').length;
  const beforeReload=sessionReads();
  await b.call('Page.reload');
  await until(()=>sessionReads()>beforeReload,'reloaded page reads the saved session',40000);
  await until(()=>text('Round 2 questions'),'current round and history survive reload',40000);
  assert.equal(await text('Question history'),true);
  assert.equal(await text('No, keep the legacy redirect permanently.'),true);
  assert.equal(await text('abcdef123456'),true);
  await capture('verification-round2-reloaded-desktop',{selector:'section[aria-label="Question round 2 answers"]'});
  await clickRadio('r2-1',0);
  await clickButton('Submit answers');
  await until(()=>text('Findings ready'),'the final answer round yields ready findings',40000);
  assert.equal(await text('The answers confirm the current implementation.'),true);
  assert.equal(await text('Verify again'),true);
  assert.equal(await text('Ask the agent a question or challenge a finding'),true);
  await setField('#operator-question','Does the regression test cover this round?');
  await clickButton('Ask question');
  await until(()=>text('Agent reply: Yes, the regression test covers this round.'),'operator question receives an agent reply',40000);
  assert.equal(questionPosts(),1,'operator question posts once');
  await capture('verification-operator-desktop',{selector:'section[aria-label="Operator question"]'});
  await capture('verification-operator-mobile',{mobile:true,selector:'section[aria-label="Operator question"]'});
  const beforeReplyReload=sessionReads();
  await b.call('Page.reload');
  await until(()=>sessionReads()>beforeReplyReload,'reloaded page restores operator replies',40000);
  await until(()=>text('Agent reply: Yes, the regression test covers this round.'),'operator reply survives reload',40000);
  assert.equal(await text('Question history'),true);
  assert.equal(await text('Does the regression test cover this round?'),true);
  await capture('verification-history-reloaded-desktop',{selector:'section[aria-label="Question history"]'});
  await until(()=>text('Reviewed actions'),'reviewed actions panel',40000);
  assert.equal(await b.evaluate(`document.querySelector('textarea[aria-label="Closing explanation"]').value`),reviewedCloseComment,'close explanation is displayed');
  assert.equal(await text(reviewedTitle),true,'update title preview is displayed');
  assert.equal(await b.evaluate(`document.querySelector('textarea[aria-label="Reviewed update body"]').value`),reviewedBody,'update body preview is displayed');
  assert.equal(await b.evaluate(`Boolean(document.querySelector('section[aria-label="Reviewed actions"] button[aria-label="Implement"]'))`),false,'Implement belongs to the S6 panel');
  await capture('reviewed-actions-desktop',{selector:'section[aria-label="Reviewed actions"]'});
  await capture('reviewed-actions-mobile',{mobile:true,selector:'section[aria-label="Reviewed actions"]'});
  await b.call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  const clickReviewButton=async label=>b.evaluate(`[...document.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===${JSON.stringify(label)}).click()`);
  const clickDialogButton=async label=>b.evaluate(`(()=>{const d=document.querySelector('[role="dialog"]');[...d.querySelectorAll('button')].find(b=>b.textContent.includes(${JSON.stringify(label)})).click();})()`);
  await clickReviewButton('Update issue');
  await until(()=>b.evaluate(`Boolean(document.querySelector('[role="dialog"]'))`),'update confirmation dialog');
  assert.equal(await text('This applies exactly the reviewed title/body payload'),true);
  await clickDialogButton('Update issue');
  await until(()=>text('Update applied'),'update receipt',40000);
  assert.equal(await text(reviewedTitle),true,'updated Issue title is visible');
  assert.equal(actionPosts(),1,'Update issue posts exactly one action');
  await capture('reviewed-actions-applied-desktop',{selector:'section[aria-label="Reviewed actions"]'});
  await clickReviewButton('Close issue');
  await until(()=>b.evaluate(`Boolean(document.querySelector('[role="dialog"]'))`),'close confirmation dialog');
  await clickDialogButton('Close issue');
  await until(()=>text('Refreshed verification is required'),'stale close error',40000);
  assert.equal(await text('The Issue changed since this verification session reviewed it. Start a new verification session and review refreshed findings.'),true);
  assert.equal(await b.evaluate(`Boolean(document.querySelector('button[aria-label="Close issue"]'))`),false,'stale actions are inactive');
  assert.equal(actionPosts(),2,'Close issue posts exactly one action request');
  await capture('reviewed-actions-stale-desktop',{selector:'section[aria-label="Reviewed actions"]'});
  await capture('reviewed-actions-stale-mobile',{mobile:true,selector:'section[aria-label="Reviewed actions"]'});
  await clickButton('Implement');
  await until(()=>b.evaluate(`Boolean(document.querySelector('[aria-label="Implementation setup"]'))`),'Implement opens the on-page setup form',40000);
  assert.equal(await b.evaluate(`document.querySelector('select[aria-label="Orchestrator model"]').value`),'gpt-6.2-sol','verification model prefills the orchestrator');
  assert.equal(await b.evaluate(`document.querySelector('select[aria-label="Orchestrator Sign-in"]').value`),'sign-in-codex');
  assert.equal(await startImplementationDisabled(),true,'Start is disabled before the subagent is chosen');
  await setSelect('Subagent Provider','claude');
  await until(async()=>!(await startImplementationDisabled()),'Start enables after a valid subagent model and Sign-in');
  assert.equal(await b.evaluate(`document.querySelector('select[aria-label="Subagent Sign-in"]').value`),'sign-in-claude');
  await capture('implementation-form-desktop',{selector:'section[aria-label="Implement Issue"]'});
  await capture('implementation-form-mobile',{mobile:true,selector:'section[aria-label="Implement Issue"]'});
  await b.call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await clickButton('Start implementation');
  await until(()=>implementationPosts()===1,'Start implementation posts exactly once');
  await until(()=>text('Implementation progress'),'implementation progress panel appears');
  await until(()=>text('Update the internal route'),'the orchestration plan and subtask are visible');
  await capture('implementation-running-desktop',{selector:'section[aria-label="Implementation progress"]'});
  const beforeRunReload=progressReads();
  await b.call('Page.reload');
  await until(()=>progressReads()>beforeRunReload,'reload restores linked implementation progress');
  await until(()=>text('Implementation progress'),'implementation progress survives reload');
  await until(()=>text('Keep the legacy route in this implementation?'),'implementation question resumes the same run');
  await b.evaluate(`document.querySelector('input[name="req-1:scope"]').click()`);
  await clickButton('Send answer');
  const resumePosts=()=>calls.filter(c=>c.method==='POST'&&c.path==='/api/automation-runs/run-impl-1/resume').length;
  await until(()=>implementationAnswers()===1,'implementation answer posts once to the existing run route');
  await until(()=>text('Partial completion'),'a confirmed PR with a failed comment is a visible partial completion',60000);
  assert.equal(await b.evaluate(`Boolean(document.querySelector('a[href="https://github.com/org/repo/pull/30"]'))`),true,'partial completion retains the PR link');
  assert.equal(await text('Completion comment not confirmed'),true);
  assert.equal(await text('Failed stage: commenting'),true);
  assert.equal(await text('Resume completion comment'),true);
  assert.equal(await text('Open completion comment'),false);
  await capture('implementation-partial-desktop',{selector:'section[aria-label="Implementation progress"]'});
  await capture('implementation-partial-mobile',{mobile:true,selector:'section[aria-label="Implementation progress"]'});
  await b.call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await clickButton('Resume completion comment');
  await until(()=>resumePosts()===1,'resume posts only the missing publication step');
  await until(()=>text('Completion comment posted'),'the resumed comment reaches completion',60000);
  assert.equal(await b.evaluate(`Boolean(document.querySelector('a[href="https://github.com/org/repo/issues/12#issuecomment-501"]'))`),true,'the confirmed comment link is visible');
  assert.equal(await text('Publication receipt: published'),true);
  assert.equal(await text('Required checks'),true);
  assert.equal(resumePosts(),1,'one resume request confirms the missing comment');
  assert.equal(implementationPosts(),1,'reload, answers, and resume never restart implementation');
  await capture('implementation-completed-desktop',{selector:'section[aria-label="Implementation progress"]'});
  await capture('implementation-completed-mobile',{mobile:true,selector:'section[aria-label="Implementation progress"]'});
  await b.call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await clickButton('Verify again');
  await until(()=>verificationPosts()===2,'Verify again starts a new session',40000);
  await until(()=>text('Verifying'),'new verification session starts',40000);
  const beforeRefresh={issues:issueCalls(),graph:graphReads(),refresh:graphRefreshes(),inbox:inboxFetches()};
  await b.evaluate(`[...document.querySelectorAll('button')].find(b=>b.textContent.includes('Refresh issue')).click()`);
  await until(()=>issueCalls()===beforeRefresh.issues+1,'manual refresh re-reads the Issue');
  await until(async()=>!(await b.evaluate(`[...document.querySelectorAll('button')].some(b=>b.textContent.includes('Loading…'))`)),'refresh finished');
  assert.equal(graphReads(),beforeRefresh.graph,'Refresh issue does not read the graph again');
  assert.equal(graphRefreshes(),beforeRefresh.refresh,'Refresh issue never refreshes the graph');
  assert.equal(inboxFetches(),beforeRefresh.inbox,'Refresh issue never fetches the Inbox');
  await b.evaluate(`(()=>{const a=[...document.querySelectorAll('a')].find(a=>a.textContent.includes('Back to Issues'));a.click();})()`);
  await until(()=>pathIs('/automations'),'Back to Issues');
  await until(()=>b.evaluate(`[...document.querySelectorAll('select')].some(s=>s.value==='org/repo')`),'Back to Issues restores repository');
  await b.evaluate(`[...document.querySelectorAll('[role=tab]')].find(t=>t.textContent.includes('Dependencies')).click()`);
  await until(()=>b.evaluate(`Boolean(document.querySelector('section[aria-label="Issue dependency graph"]'))`),'retained Issues snapshot panel');
  assert.equal(inboxFetches(),0,'Back to Issues does not fetch Inbox issues');
  assert.equal(graphRefreshes(),0,'Back to Issues does not refresh the Issues snapshot');

  await navigate('/automations/issues/5?repo=org%2Frepo');
  await until(()=>text('Closed prerequisite'),'closed issue detail');
  assert.equal(await text('closed'),true);
  await capture('closed-issue-desktop',{selector:'main'});
  await navigate('/automations/issues/7?repo=org%2Fother');
  await until(()=>text('External dependency'),'cross-repository issue detail');
  assert.equal(await text('org/other · Issue #7'),true);
  await capture('cross-repository-mobile',{mobile:true,selector:'main'});

  await navigate('/automations/issues/404?repo=org%2Frepo');
  await until(()=>b.evaluate(`Boolean(document.querySelector('[role="alert"]'))`),'not-found alert');
  assert.equal(await text('Issue #404 was not found in org/repo.'),true);
  assert.equal(await pathIs('/automations/issues/404'),true,'missing Issue never redirects');
  assert.equal(await b.evaluate(`Boolean(document.querySelector('a[href="https://github.com/org/repo/issues/404"]'))`),true,'explicit GitHub link');
  await capture('error-desktop',{selector:'main'});
  await capture('error-mobile',{mobile:true,selector:'main'});

  await navigate('/automations/issues/403?repo=org%2Frepo');
  await until(()=>b.evaluate(`Boolean(document.querySelector('[role="alert"]'))`),'access-denied alert');
  assert.equal(await text('GitHub did not allow reading Issue #403 in org/repo.'),true);
  assert.equal(await pathIs('/automations/issues/403'),true,'access error never redirects');
  await capture('access-denied-desktop',{selector:'main'});

  console.log(JSON.stringify({result:'passed',checks:[
    'SVG node anchor uses the internal Issue URL and _self',
    'SVG node anchor is keyboard focusable and the node list covers external context',
    'keyboard Enter on the focused SVG node navigates inside the dashboard',
    'mouse selection of the SVG node navigates inside the dashboard',
    'Back to Issues restores the query repository without fetching Inbox issues or refreshing the Issues snapshot',
    'manual Refresh issue re-reads only the Issue',
    'closed and cross-repository Issue pages render',
    'not-found and access-denied states stay in the dashboard with explicit GitHub links',
    'verification start renders the recorded Issue version and main commit',
    'Yes accepts the recommendation and Custom Answer accepts nonempty operator text',
    'Submit stays disabled until every question in the round is answered',
    'submission opens the next round and the same-session history survives reload',
    'ready findings offer Verify again and an operator question that receives a reply',
    'operator reply and round history survive reload; Verify again starts a new session',
    'reviewed Close and Update actions show the exact explanation and title/body diff',
    'explicit Update confirmation applies the reviewed payload and shows a durable receipt',
    'a changed Issue makes Close stale, removes the mutation controls, and shows refresh-required guidance',
    'Implement opens the on-page form, prefills the verification model, and gates Start until both roles are valid',
    'Start implementation posts once and shows the durable plan and subtask state',
    'implementation progress and questions survive reload on the same run',
    'answering an implementation question uses the existing run route and resumes the same run',
    'a failed completion comment shows partial completion with the retained PR link, checks, and failed stage',
    'resume posts only the missing comment and success requires both receipts',
    'completed publication shows the PR link, checks, comment link, and receipt on the issue page',
    'desktop and mobile screenshots captured',
  ],screenshots:captured,apiCalls:calls.length,issueReads:issueCalls(),graphReads:graphReads(),graphRefreshes:graphRefreshes(),inboxFetches:inboxFetches()}));
} finally {
  if(b) await b.close();
  if(server.exitCode===null) {const ended=once(server,'exit');process.kill(-server.pid,'SIGTERM');await ended;}
  log.end();
  await writeFile(nextEnvPath,originalNextEnv);
  await rm(temporary,{recursive:true,force:true,maxRetries:3});
}
