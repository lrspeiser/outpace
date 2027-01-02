import { workflows } from './workflows.js';
import { guideDrawings } from './guide.js';
import { viewer, previewModel } from './view.js';
const $ = (id) => document.getElementById(id),
  bridge = window.chrome.webview;
const json = (x) => JSON.stringify(x, null, 2),
  wait = (ms) => new Promise((r) => setTimeout(r, ms));
let doc,
  library,
  request,
  initial = false,
  selected,
  tools,
  strokes = [],
  pinned = false,
  gpu,
  stream = '',
  page = 'Model';
function el(parent, tag, text, cls) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  parent.append(n);
  return n;
}
const row = (p) => el(p, 'div', null, 'row');
function status(text) {
  $('status').textContent = text;
  $('status').title = text;
}
function modal(title) {
  $('modal').classList.toggle('updateDialog', title === 'Outpace updates');
  $('caption').textContent = title;
  $('content').replaceChildren();
  if (!$('modal').open) $('modal').showModal();
  return $('content');
}
function failed(e) {
  if (e.detached) return;
  if (e.stopped || e.locked) {
    run(stopped)();
    return;
  }
  const why = e.message || String(e);
  status(why);
  if (!$('modal').open) modal('Outpace');
  el($('content'), 'p', why).scrollIntoView({ block: 'nearest' });
}
function run(fn) {
  return async () => {
    try {
      await fn();
    } catch (e) {
      failed(e);
    }
  };
}
function btn(parent, text, fn, cls) {
  const b = el(parent, 'button', text, cls);
  b.onclick = run(fn);
  return b;
}
function card(p, title, hint, fn) {
  const b = btn(p, '', fn, 'card');
  el(b, 'b', title);
  if (hint) el(b, 'small', hint);
}
function details(p, title, data) {
  const d = el(p, 'details');
  el(d, 'summary', title);
  el(d, 'pre', json(data));
  return d;
}
function table(p, rows) {
  if (!rows?.length) {
    el(p, 'p', 'No entries yet.');
    return;
  }
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const t = el(p, 'table'),
    h = el(t, 'tr');
  keys.forEach((k) => el(h, 'th', k.replaceAll('_', ' ')));
  for (const r of rows) {
    const tr = el(t, 'tr');
    for (const k of keys) el(tr, 'td', typeof r[k] === 'object' ? json(r[k]) : r[k]);
  }
}
const background = new Set([
  'selection',
  'handoff',
  'commands',
  'ack',
  'subscriptions',
  'syncSaved',
  'projectPicture',
]);
// Long-running turns have a separate process and reply channel for each design.
// Navigation stays on the main engine. Never apply an old reply to the new editor.
const turns = new Map(),
  updates = new Map(),
  drafts = new Map();
const projectID = (item = doc) => item && item.project + '/' + (item.branch || 'main');
let projectOrder;
function updateJobs() {
  $('home').textContent = turns.size
    ? 'Projects · ' + turns.size + ' working'
    : updates.size
      ? 'Projects · ' + updates.size + ' new'
      : 'Projects';
  if (!turns.size) projectOrder = null;
  for (const line of $('content').querySelectorAll('[data-job]')) {
    const id = line.dataset.job;
    const state = turns.has(id) ? 'Working…' : updates.get(id)?.state;
    line.textContent = state || '';
    line.hidden = !state;
    line.classList.toggle('attention', state === 'Check chat');
    line.closest('.projectGroup').querySelector('.jobStop').hidden = !turns.has(id);
  }
}
function stopProject(id) {
  const turn = turns.get(id);
  if (!turn || turn.stopping) return;
  turn.stopping = true;
  if (id === projectID()) $('phase').textContent = 'Stopping…';
  bridge.postMessage({ action: 'stopTurn', turn: id });
}
function feedbackControl() {
  const turn = turns.get(projectID());
  $('feedback').hidden = !turn?.steer || turn.stopping;
}
function feedbackPanel() {
  const id = projectID(),
    job = turns.get(id);
  if (!job?.steer) throw Error('Wait for a live Agent turn.');
  const panel = modal('Adjust this turn'),
    field = el(panel, 'textarea');
  field.placeholder = 'Describe the change to make while work continues';
  field.rows = 4;
  field.maxLength = 3500;
  const info = el(panel, 'p', 'Outpace will confirm when Codex accepts the change.');
  const b = btn(
    panel,
    'Send change',
    () => {
      if (!field.value.trim()) return;
      if (turns.get(id) !== job || !job.steer)
        throw Error('This turn ended. Copy your change to the next message.');
      const token = crypto.randomUUID();
      b.disabled = true;
      info.textContent = 'Waiting for confirmation…';
      job.feedback = { token, b, info };
      bridge.postMessage({ action: 'steer', turn: id, id: token, text: field.value.trim() });
    },
    'accent',
  );
  field.focus();
}
function resumeTurn() {
  feedbackControl();
  const turn = turns.get(projectID());
  if (!turn || (request && !background.has(request.action))) return;
  working('chat');
  startedAt = turn.start;
  activityAt = turn.activity;
  stepCount = turn.steps;
  stream = turn.stream;
  $('phase').textContent = turn.phase;
  document.body.classList.add('busy');
  $('stop').hidden = false;
  const p = $('messages');
  const pending = $('pending') || el(p, 'div', null, 'message');
  pending.id = 'pending';
  pending.textContent = turn.stream || turn.phase;
  p.scrollTop = p.scrollHeight;
  tick();
}
function completeTurn(data, turn) {
  turns.delete(data.turn);
  feedbackControl();
  if (turn.feedback)
    turn.feedback.info.textContent =
      'This turn ended before confirmation. Check the chat before resending.';
  const active = projectID() === data.turn;
  const error = data.error || data.result?.sendError;
  const state = data.stopped ? 'Stopped' : error ? 'Check chat' : 'Reply ready';
  const visible = active && !$('modal').open && (!request || background.has(request.action));
  if (active && (!request || background.has(request.action))) {
    finish();
    document.body.classList.remove('busy');
    $('stop').hidden = true;
    status(error || state);
  }
  if (!visible || error) updates.set(data.turn, { state, topic: turn.topic, error });
  updateJobs();
  if (!visible || data.stopped) {
    if (data.stopped && visible) {
      messages();
      status('Stopped · Review saved results before continuing.');
      if (!turn.guide) $('prompt').value = turn.text;
    }
    turn.reject({ detached: true });
  } else if (data.error) {
    messages();
    turn.reject(Object.assign(Error(data.error), { locked: data.locked }));
  } else turn.resolve(data.result);
}

function rpc(action, args = {}) {
  if (request && background.has(request.action)) {
    return wait(40).then(() => rpc(action, args));
  }
  if (request) throw Error('Wait for the current operation to finish.');
  const id = projectID();
  if (
    turns.size &&
    [
      'disconnect',
      'signIn',
      'activateKey',
      'removeKey',
      'account',
      'restart',
      'trash',
      'sharing',
      'github',
      'librarySettings',
    ].includes(action)
  )
    throw Error('Finish or stop project work first.');
  if (
    turns.has(id) &&
    !background.has(action) &&
    !['init', 'open', 'new', 'openFile', 'updates', 'showFolder'].includes(action)
  )
    throw Error('This project is working. Open another project or stop this one first.');
  if (!background.has(action)) {
    document.body.classList.add('busy');
    $('stop').hidden = false;
    if (!locked()) working(action);
  }
  if (!background.has(action))
    status(
      action === 'signIn'
        ? 'Opening ChatGPT sign-in…'
        : action === 'init'
          ? 'Loading projects…'
          : 'Working on ' + action + '…',
    );
  if (!background.has(action)) stream = '';
  if (action === 'chat') {
    const p = $('messages');
    p.querySelector('.recovery')?.remove();
    if (!args.guide) el(p, 'div', args.text, 'message user');
    el(p, 'div', 'Starting…', 'message').id = 'pending';
    p.scrollTop = p.scrollHeight;
  }
  return new Promise((resolve, reject) => {
    if (action === 'chat') {
      turns.set(id, {
        resolve,
        reject,
        topic: args.topic || 'design',
        phase: 'Starting…',
        steps: 0,
        start: Date.now(),
        activity: Date.now(),
        stream: '',
        text: args.text,
        guide: args.guide,
      });
      updates.delete(id);
      updateJobs();
    } else request = { resolve, reject, action };
    bridge.postMessage({
      action,
      project: doc?.project,
      branch: args.project && args.project !== doc?.project ? 'main' : doc?.branch || 'main',
      ...args,
    });
  });
}
bridge.addEventListener('message', ({ data }) => {
  if (data.initial) {
    initial = true;
    return;
  }
  if (data.turn) {
    const turn = turns.get(data.turn);
    if (!turn) return;
    if (!data.progress) return completeTurn(data, turn);
    const e = data.progress;
    turn.activity = Date.now();
    if (e.event === 'steer_ready' || e.event === 'steer_closed') {
      turn.steer = e.event === 'steer_ready';
      feedbackControl();
      return;
    }
    if (e.event === 'steer_reply' && turn.feedback?.token === e.id) {
      turn.feedback.info.textContent = e.accepted
        ? 'Change accepted. You can close this window.'
        : 'The change was not accepted. Try again.';
      if (!e.accepted) turn.feedback.b.disabled = false;
      turn.feedback = null;
      return;
    }
    if (e.event === 'delta') turn.stream += e.text;
    if (e.event === 'checkpoint' && e.view?.glb) {
      turn.preview = e.view;
      (turn.checkpoints ??= []).push({ label: e.text, view: e.view });
      if (turn.checkpoints.length > 8) turn.checkpoints.shift();
    }
    if (e.event === 'tool_finish' && e.outcome === 'completed') turn.steps++;
    turn.phase = e.text || e.tool || turn.phase;
    if (data.turn !== projectID() || turn.stopping || (request && !background.has(request.action)))
      return;
  }
  if (data.progress) {
    const e = data.progress;
    if (e.event === 'plan_usage') {
      if (connection && Object.keys(e.windows || {}).length) {
        connection.status = $('client').selectedOptions[0].text + ' connected · ' + e.summary;
        connection.detail = e.detail;
        $('account').textContent = connection.status;
        $('account').title = connection.detail;
      }
      return;
    }
    if (locked()) $('notice').textContent = e.text || 'Connecting…';
    if (stopping) return;
    activityAt = Date.now();
    if (e.event === 'checkpoint' && gpu && page === 'Model' && e.view?.glb) {
      const job = turns.get(projectID());
      if (job?.checkpoints?.length) {
        const bar = $('stages');
        bar.replaceChildren();
        const menu = chooser(
          bar,
          job.checkpoints.map((x, i) => [String(i), x.label]),
        );
        menu.selectedIndex = Math.max(
          0,
          job.paused ? job.checkpoints.indexOf(job.paused) : job.checkpoints.length - 1,
        );
        menu.onchange = run(async () => {
          job.paused = job.checkpoints[menu.selectedIndex];
          await gpu.load(job.paused);
        });
        btn(bar, 'Follow live', async () => {
          job.paused = null;
          menu.selectedIndex = menu.options.length - 1;
          await gpu.load({ view: job.preview });
        });
        if (job.paused) return;
      }
      const seq = ++previewNumber;
      gpu
        .load({ view: e.view })
        .then(() => {
          if (previewNumber === seq) $('legend').textContent = 'Preview · ' + e.text;
        })
        .catch(() => {});
    }
    if (e.event === 'tool_finish' && e.outcome === 'completed') stepCount++;
    const phase =
      e.event === 'delta'
        ? 'Writing response…'
        : e.event === 'tool_finish'
          ? (e.outcome === 'completed' ? 'Finished ' : 'Could not complete ') +
            e.tool.replaceAll('_', ' ')
          : e.text || e.tool?.replaceAll('_', ' ') || 'Working…';
    if (phase !== $('phase').textContent) {
      $('phase').textContent = phase;
      const log = $('activityLog');
      el(log, 'div', phase);
      if (log.childElementCount > 30) log.firstChild.remove();
      log.scrollTop = log.scrollHeight;
    }
    tick();
    if (e.event === 'delta') stream += e.text;
    if ($('pending')) {
      $('pending').textContent = stream || e.text || e.tool || e.event;
      $('messages').scrollTop = $('messages').scrollHeight;
    }
    status((e.tool || stream || e.text || e.name || e.event).slice(-160));
    return;
  }
  const job = request;
  if (!job) return;
  request = null;
  if (!background.has(job.action)) {
    document.body.classList.remove('busy');
    $('stop').hidden = true;
    finish();
    resumeTurn();
  }
  if (!background.has(job.action)) status(data.cancelled ? 'Cancelled' : 'Ready');

  if (data.error)
    job.reject(
      Object.assign(Error(data.error), {
        locked: data.locked,
        stopped: data.stopped || data.error.startsWith('Operation stopped'),
      }),
    );
  else job.resolve(data.result);
});
function chooser(p, items) {
  const s = el(p, 'select');
  for (const [k, v] of items) s.add(new Option(v, k));
  return s;
}
function nameDialog(rename = false) {
  const p = modal(rename ? 'Rename project' : 'New project'),
    r = row(p),
    input = el(r, 'input');
  input.type = 'text';
  input.maxLength = 120;
  input.value = rename ? doc.title : 'Untitled design';
  const submit = btn(
    r,
    rename ? 'Rename' : 'Create project',
    () => open(rename ? 'rename' : 'new', { title: input.value }),
    'accent',
  );
  input.onkeydown = (e) => {
    if (e.key === 'Enter') submit.click();
  };
  input.select();
}
function savedRequest() {
  return doc?.codexDrafts?.[$('topic').value];
}
function restoreRequest() {
  const draft = savedRequest();
  if (!draft) return;
  $('quality').value = draft.quality || 'auto';
  $('agent').checked = !!draft.agent;
  $('prompt').value = draft.text;
  strokes = draft.strokes || [];
  $('draw').textContent = strokes.length ? 'Sketch ✓' : 'Sketch';
  $('prompt').rows = 6;
  $('prompt').scrollTop = 0;
}
let connection,
  stopping = false,
  startedAt,
  activityAt,
  stepCount = 0,
  timer,
  previewNumber = 0;
function locked() {
  return document.body.classList.contains('locked');
}
function lock() {
  connection = null;
  $('modal').close();
  document.body.classList.add('locked');
}
function cancel() {
  if (turns.has(projectID()) && (!request || background.has(request.action)))
    return stopProject(projectID());
  if (!request || stopping || request.action === 'selection') return;
  stopping = true;
  $('phase').textContent = 'Stopping…';
  $('notice').textContent = 'Stopping…';
  bridge.postMessage({ action: 'cancel' });
}
function tick() {
  const now = Date.now(),
    elapsed = Math.floor((now - startedAt) / 1000),
    quiet = Math.floor((now - activityAt) / 1000);
  $('elapsed').textContent =
    Math.floor(elapsed / 60) +
    ':' +
    String(elapsed % 60).padStart(2, '0') +
    (stepCount ? ' · ' + stepCount + ' completed' : '') +
    (quiet >= 20 ? ' · Last update ' + quiet + 's ago' : '');
}
function working(action) {
  clearInterval(timer);
  startedAt = activityAt = Date.now();
  stepCount = 0;
  $('phase').textContent = action === 'chat' ? 'Starting…' : 'Working…';
  $('activity').hidden = false;
  $('activityLog').replaceChildren();
  $('send').hidden = true;
  for (const id of ['provider', 'topic', 'attach', 'draw', 'quality', 'agent', 'prompt'])
    $(id).disabled = true;
  tick();
  timer = setInterval(tick, 1000);
}
function finish() {
  clearInterval(timer);
  $('activity').hidden = true;
  $('send').hidden = false;
  for (const id of ['provider', 'topic', 'attach', 'draw', 'quality', 'agent', 'prompt'])
    $(id).disabled = false;
  stopping = false;
}
let hasProjectKey = false;

function billingChoice(parent, label, description, expanded) {
  const panel = el(parent, 'details', null, 'billingChoice');
  panel.name = 'billing';
  const title = el(panel, 'summary');
  el(title, 'b', label);
  el(title, 'small', description);
  panel.open = expanded;
  return panel;
}

function apiSetup(buttons, saved, expanded) {
  const panel = billingChoice(
    buttons,
    saved ? 'Replace key or change model' : 'Use an API key provided by my team',
    'Connect directly with a team or personal OpenAI key.',
    expanded,
  );
  panel.classList.add('apiSetup');
  el(
    panel,
    'p',
    'OpenAI bills the project that owns the key separately from ChatGPT. Windows protects your key on this PC. The key needs Models read and Responses write.',
  );
  const links = row(panel);
  btn(links, 'Get an API key ↗', () => rpc('clientHelp', { provider: 'apiKey' }));
  btn(links, 'Limits ↗', () => rpc('clientHelp', { provider: 'apiLimits' }));
  btn(links, 'Prices ↗', () => rpc('clientHelp', { provider: 'apiPrices' }));
  const input = el(panel, 'input');
  input.type = 'password';
  input.autocomplete = 'off';
  input.spellcheck = false;
  input.maxLength = 512;
  input.placeholder = 'Paste project key (sk-…)';
  input.setAttribute('aria-label', 'OpenAI API key');
  const controls = row(panel);
  const model = chooser(controls, [
    ['sol', 'Sol 6.2 · High'],
    ['terra', 'Terra 6.1 · High'],
    ['luna', 'Luna 6 · High'],
    ['astra', 'Astra 6.3 · High'],
  ]);
  model.setAttribute('aria-label', 'API model');
  model.value = saved?.model || 'astra';
  const activate = btn(
    controls,
    'Activate API billing',
    () => {
      const key = input.value.trim();
      input.value = '';
      return connect('codex', 'activateKey', null, { key, model: model.value });
    },
    'accent',
  );
  activate.disabled = true;
  input.oninput = () => {
    activate.disabled = !input.value.trim();
  };
  input.onkeydown = (e) => {
    if (e.key === 'Enter') activate.click();
  };
  panel.ontoggle = () => {
    if (panel.open) input.focus();
    else {
      input.value = '';
      activate.disabled = true;
    }
  };
  el(
    panel,
    'small',
    'Activation checks model access without a prompt. All Outpace OpenAI chats on this PC use the selected model until you remove the key.',
  );
}
async function connect(provider, action, reason, credentials) {
  lock();
  const choice = $('client');
  choice.value = provider;
  choice.disabled = false;
  const buttons = $('connectActions');
  buttons.replaceChildren();
  const notice = $('notice');
  const name = choice.selectedOptions[0].text;
  $('privacy').textContent =
    provider === 'codex'
      ? 'Outpace verifies your ChatGPT account without sending a message or opening a project.'
      : 'Checking sends a short READY test through ' +
        name +
        '. It may count toward usage. No project data is sent.';
  let result = reason;
  if (action) {
    choice.disabled = true;
    $('welcome').textContent =
      action === 'signIn' ? 'Finish signing in' : 'Checking your connection';
    notice.textContent =
      action === 'signIn' ? 'Continue in your browser.' : 'Connecting to ' + name + '…';
    btn(buttons, 'Cancel', cancel);
    try {
      result = await rpc(action, { provider, ...credentials });
      if (action === 'removeKey' && !result.issue) hasProjectKey = false;
      if (result.api || result.issue === 'key') hasProjectKey = true;
      credentials = null;
    } catch (e) {
      result = { status: e.stopped ? 'Check cancelled.' : e.message };
    } finally {
      choice.disabled = false;
    }
    buttons.replaceChildren();
    if (result.connected) {
      connection = result;
      $('quality').hidden = !!result.api;
      const gpt = $('provider').querySelector('option[value="codex"]');
      if (gpt) gpt.textContent = result.api ? 'OpenAI API · Metered' : 'ChatGPT · Codex';
      $('provider').value = provider;
      $('account').textContent = result.status;
      $('account').title = result.detail || result.status;
      document.body.classList.remove('locked');
      if (doc) {
        messages();
        status(result.api ? result.status : 'Connected · ' + name);
        $('prompt').focus();
      } else await home(true);
      return true;
    }
  }
  $('welcome').textContent =
    result?.issue === 'login' ? 'Sign in to continue' : 'Connect to Outpace';
  notice.textContent =
    provider === 'codex' && result?.issue === 'missing'
      ? 'Use an OpenAI API key below or install Codex to use your ChatGPT subscription.'
      : result?.status || 'Choose the account you want to use for design work.';
  const check = () => connect(provider, 'account'),
    login = () => connect(provider, 'signIn');
  const codex = provider === 'codex';
  const saved = codex && (hasProjectKey || result?.api || result?.issue === 'key');
  if (codex && !result?.status)
    notice.textContent = saved
      ? 'Manage the OpenAI API key on this PC.'
      : 'Choose how to connect. You only need one option.';
  if (saved) {
    btn(buttons, 'Check saved key', check, 'accent');
    btn(buttons, 'Remove key', () => connect('codex', 'removeKey'));
  } else {
    const plan = codex
      ? billingChoice(
          buttons,
          'Use my ChatGPT subscription',
          'Sign in through Codex and use your plan’s allowance.',
          !!result && action !== 'activateKey' && result.issue !== 'invalid',
        )
      : null;
    const controls = plan ? row(plan) : buttons;
    if (result?.issue === 'login') {
      btn(controls, 'Sign in with ' + name, login, 'accent');
      btn(controls, 'Check again', check);
    } else {
      btn(
        controls,
        result?.issue && result.issue !== 'invalid' ? 'Try again' : 'Check connection',
        check,
        'accent',
      );
      if (result?.issue !== 'missing') btn(controls, 'Sign in with ' + name, login);
    }
    if (result?.issue === 'missing')
      btn(controls, codex ? 'Get Codex' : 'Get ' + name, () => rpc('clientHelp', { provider }));
  }
  if (codex) {
    apiSetup(buttons, saved ? result || {} : null, action === 'activateKey');
    $('privacy').textContent = saved
      ? 'Remove the saved key to switch back to your ChatGPT subscription. Your Codex login stays unchanged.'
      : 'Checking your connection does not send a chat message. You can change accounts later in AI connection.';
  }
  btn(buttons, 'Updates', () => updatePanel());
  if (action === 'activateKey') buttons.querySelector('input').focus();
  else buttons.querySelector('summary, button').focus();
  return false;
}
async function start() {
  lock();
  try {
    const pref = await rpc('startup');
    hasProjectKey = !!pref.hasKey;
    return await connect(
      pref.provider,
      pref.automatic && pref.provider === 'codex' ? 'account' : null,
    );
  } catch (e) {
    if (!locked()) throw e;
    return connect('codex', null, { status: e.message });
  }
}
function accountPanel() {
  if (turns.size) throw Error('Finish or stop project work before changing accounts.');
  const p = modal('AI connection');
  if (doc?.windowsAgentLinks?.[connection.provider + '/' + $('topic').value]) {
    el(
      p,
      'p',
      'Agent mode continues the provider thread for this project and topic. Starting a new thread keeps the Outpace conversation.',
    );
    btn(row(p), 'Start a new agent thread', () =>
      open('resetThread', { provider: connection.provider, topic: $('topic').value }),
    );
  }
  el(p, 'h3', connection.status);
  if (connection.detail) el(p, 'p', connection.detail);
  const r = row(p);
  btn(r, 'Check connection', () => connect(connection.provider, 'account'), 'accent');
  btn(r, connection.api ? 'Manage API key' : 'Switch account', () =>
    connect(connection.provider, null, connection.api ? connection : null),
  );
  btn(r, 'Disconnect', async () => {
    const provider = connection.provider;
    await rpc('disconnect');
    await connect(provider, null, {
      status: 'Disconnected from Outpace. Your Windows client stays signed in.',
    });
  });
}
async function stopped() {
  const project = doc?.project,
    branch = doc?.branch;
  const ok = await start();
  if (ok && project) {
    await open('open', { project, branch });
    status('Stopped · Review saved results before continuing.');
  }
}
const sharing = (action, args = {}) => rpc('sharing', { request: { action, ...args } });
const github = (action, confirm = false) => rpc('github', { request: { action, confirm } });
async function sharePanel() {
  const p = modal('Project sharing');
  const state = await github('account');
  if (state.state !== 'signed_in') {
    el(p, 'h3', 'Connect GitHub');
    el(
      p,
      'p',
      state.message ||
        'Share an encrypted copy of your project in a private GitHub repository. GitHub sign-in is separate from your design assistant.',
    );
    if (['starting', 'pending'].includes(state.state)) {
      if (!state.message)
        el(p, 'p', 'Complete sign-in at github.com/login/device in your browser.');
      if (state.code) el(p, 'h2', state.code);
      btn(row(p), 'Check sign-in', sharePanel);
    } else
      btn(
        row(p),
        'Sign in with GitHub',
        async () => {
          await github('sign_in', true);
          await wait(1200);
          await sharePanel();
        },
        'accent',
      );
    return;
  }
  const r = row(p);
  el(r, 'b', 'GitHub · ' + state.login);
  btn(r, 'Disconnect GitHub', async () => {
    await github('sign_out', true);
    await sharePanel();
  });
  const config = await rpc('librarySettings', { account_id: state.id });
  const setting = row(p);
  const allProjects = el(setting, 'input');
  allProjects.type = 'checkbox';
  allProjects.id = 'library-sync';
  allProjects.checked = config.enabled;
  el(setting, 'label', 'Sync all my projects across Mac and Windows').htmlFor = allProjects.id;
  el(
    p,
    'p',
    'Include existing and new designs, sent chats, previews, CAD and imported STEP assemblies. Automatically approve your other devices signed in to this GitHub account. Trash, unsent drafts and reference uploads stay local. Turning this off keeps existing links.',
  );
  allProjects.onchange = run(async () => {
    await rpc('librarySettings', {
      account_id: state.id,
      enabled: allProjects.checked,
      confirm: true,
    });
    await sharePanel();
  });
  const local = (await sharing('list')).projects;
  const needsAttention = (link) =>
    link.conflict || link.state === 'conflict' || link.state === 'pending';
  local.sort(
    (a, b) =>
      Number(!!needsAttention(b)) - Number(!!needsAttention(a)) ||
      (b.activity_at || 0) - (a.activity_at || 0),
  );
  const attention = local.filter(needsAttention).length;
  if (attention) el(p, 'h3', 'Needs attention · ' + attention);
  const bound = local.find((link) => link.project === doc?.project);
  if (doc && doc.branch === 'main' && !doc.board && !bound) {
    el(p, 'h3', doc.title);
    el(
      p,
      'p',
      'Create a private repository for this design, including the chat, versions and previews. Unsent drafts and local folder permissions stay on this PC.',
    );
    const line = row(p);
    const include = el(line, 'input');
    include.type = 'checkbox';
    el(line, 'span', 'Include uploaded reference documents');
    btn(row(p), 'Review sharing', () => {
      const q = modal('Share ' + doc.title + '?');
      el(
        q,
        'p',
        'Create a new private GitHub repository under ' +
          state.login +
          ' and upload this project ' +
          (include.checked ? 'including' : 'excluding') +
          ' reference documents. No collaborators will be invited.',
      );
      btn(
        row(q),
        'Create private repository and upload',
        async () => {
          await sharing('create', {
            account_id: state.id,
            project: doc.project,
            scope: 'workspace',
            confirm: true,
            include_attachments: include.checked,
          });
          await sharePanel();
        },
        'accent',
      );
    });
  }
  for (const link of local) {
    card(
      p,
      link.repo,
      [
        link.state,
        link.scope === 'workspace' ? 'Whole project' : 'Approved CAD',
        link.auto_sync ? 'Automatic' : 'Paused',
        link.last_sync ? new Date(link.last_sync * 1000).toLocaleString() : '',
      ]
        .filter(Boolean)
        .join(' · '),
      async () => {
        const repo = link.repo;
        const info = await sharing('status', { repo });
        const q = modal(repo);
        el(q, 'p', 'Signed in as ' + info.login + ' · ' + info.state);
        el(q, 'p', 'This device · ' + info.device);
        if (info.approved) {
          if (info.conflict)
            btn(row(q), 'Compare conflicting versions', async () => {
              const workspace = link.scope === 'workspace';
              const compare = workspace
                ? await sharing('review_conflict', { repo, account_id: state.id })
                : info.conflict;
              const pin = workspace
                ? { local_marker: compare.local_marker, remote_marker: compare.remote_marker }
                : { revision: info.revision };
              const panel = modal('Resolve sync conflict');
              details(panel, 'Compare saved versions', compare).open = true;
              for (const [choice, label] of [
                ['local', 'Use this PC’s version'],
                ['remote', 'Use the version on GitHub'],
              ]) {
                btn(row(panel), label, async () => {
                  if (!confirm(label + ' for ' + repo + ' and sync it to other devices?')) return;
                  const result = await sharing('resolve', {
                    repo,
                    account_id: state.id,
                    ...pin,
                    choice,
                    confirm: true,
                  });
                  if (result.project && ['published', 'current', 'received'].includes(result.state))
                    await open('open', {
                      project: result.project,
                      branch: result.branch || 'main',
                    });
                  else details(panel, 'Sync result', result).open = true;
                });
              }
            });
          el(
            q,
            'p',
            info.auto_sync
              ? 'Saved changes sync while Outpace is running.'
              : 'Automatic sync is off on this device.',
          );
          btn(
            row(q),
            info.auto_sync
              ? 'Pause automatic sync'
              : 'Automatically send and receive saved changes',
            async () => {
              await sharing('automatic', {
                repo,
                enabled: !info.auto_sync,
                account_id: state.id,
                confirm: true,
              });
              await sharePanel();
            },
          );
          el(
            q,
            'p',
            'Sync sends local changes and receives remote edits. Conflicting versions require review.',
          );
          btn(
            row(q),
            'Sync now',
            async () => {
              const result = await sharing('sync', { repo, confirm: true, account_id: state.id });
              if (['current', 'received', 'published'].includes(result.state) && result.project)
                await open('open', { project: result.project, branch: result.branch || 'main' });
              else details(q, 'Sync result', result).open = true;
            },
            'accent',
          );
        }
        for (const device of info.requests || []) {
          const box = el(q, 'div', null, 'receipt');
          el(
            box,
            'p',
            'Verify the fingerprint shown on ' +
              device.login +
              '’s other device before approval.\n' +
              device.device,
          );
          btn(box, 'Approve this device', async () => {
            await sharing('approve', {
              repo,
              device: device.device,
              confirm: true,
              account_id: state.id,
            });
            await sharePanel();
          });
        }
        details(q, 'Members and devices', info);
      },
    );
  }
  btn(row(p), 'Find shared projects', async () => {
    const all = await github('shared');
    const q = modal('Shared projects');
    const available = [...all.projects, ...all.invitations].filter(
      (x) => !local.some((item) => item.repo === x.repo),
    );
    if (!available.length) el(q, 'p', 'No other shared projects found.');
    for (const item of available)
      card(
        q,
        item.repo,
        item.invitation
          ? 'Accept invitation and request device access'
          : 'Request access for this device',
        async () => {
          const result = await sharing('join', {
            repo: item.repo,
            invitation: item.invitation,
            confirm: true,
            account_id: state.id,
          });
          details(q, 'Device request', result).open = true;
        },
      );
  });
}

async function agentSetup(provider = connection.provider) {
  const q = modal('Connect an external agent');
  el(
    q,
    'p',
    'Give your chosen client access to the local Outpace workspace. This includes design tools and saved project data. Only connect clients you trust.',
  );
  const choice = chooser(row(q), [
    ['codex', 'Codex'],
    ['claude', 'Claude Code'],
    ['gemini', 'Antigravity CLI'],
  ]);
  choice.value = provider;
  choice.onchange = run(() => agentSetup(choice.value));
  const setup = await rpc('agentSetup', { provider });
  el(
    q,
    'p',
    'Check existing Outpace or McCAD registrations first. If there is no matching registration, review and run this command in PowerShell.',
  );
  const command = el(q, 'textarea');
  command.readOnly = true;
  command.rows = 3;
  command.value = setup.command;
  btn(row(q), 'Copy command', () => {
    command.select();
    if (!document.execCommand('copy')) status('Press Ctrl+C to copy the command.');
  });
  el(q, 'p', 'Restart the client and ask it to run the connection check below within 30 minutes.');
  el(q, 'pre', 'Call outpace_connect with code ' + setup.code);
  btn(
    row(q),
    'Verify connection',
    async () => {
      const result = await rpc('agentSetup', { provider, verify: setup.code });
      if (result.verified)
        el(modal('Agent connected'), 'p', 'The selected client successfully called Outpace.');
    },
    'accent',
  );
}
function handoffPanel() {
  const q = modal('Read-only handoff');
  el(
    q,
    'p',
    'Send a task to an installed client. The client can read this request and return a reply to this conversation. It cannot edit your design.',
  );
  const provider = chooser(row(q), [
    ['codex', 'Codex'],
    ['claude', 'Claude Code'],
  ]);
  if (connection.provider === 'claude') provider.value = 'claude';
  const task = el(q, 'textarea');
  task.rows = 5;
  task.maxLength = 4000;
  task.placeholder = 'Ask a question. Include only information you want to share.';
  const repo = el(row(q), 'input');
  repo.placeholder = 'Optional GitHub owner/repo';
  el(
    q,
    'p',
    'Adding a repository grants read access to its default branch name, commit and file counts through Git. File contents stay private.',
  );
  btn(
    row(q),
    'Send task',
    () =>
      open('agentTask', {
        provider: provider.value,
        task: task.value,
        repository: repo.value,
        topic: $('topic').value,
      }),
    'accent',
  );
}
$('version').textContent =
  window.OUTPACE_VERSION?.replace(/^.*-preview\./, 'Preview ') || 'Updates';
$('version').onclick = run(() => updatePanel('check'));
async function updatePanel(mode = 'state') {
  const q = modal('Outpace updates');
  el(
    q,
    'p',
    mode === 'download' || mode === 'automatic'
      ? 'Checking the release signature and preparing the update…'
      : 'Reading update settings…',
  );
  const info = await rpc('updates', { mode });
  if (!$('modal').open || !$('modal').classList.contains('updateDialog')) return;
  q.replaceChildren();
  el(q, 'h3', 'Installed · ' + info.installed);
  const setting = chooser(row(q), [
    ['notify', 'Check automatically and notify me'],
    ['automatic', 'Download and install automatically on exit'],
    ['off', 'Only check when I ask'],
  ]);
  setting.value = info.automatic ? 'automatic' : info.checks ? 'notify' : 'off';
  el(
    q,
    'p',
    info.checks
      ? 'Outpace checks GitHub at launch and every six hours while open. No project data is sent. Verified updates install when you close the app.'
      : 'Automatic checks are paused. Use Check now to look for a release.',
  );
  setting.onchange = run(() => updatePanel(setting.value));
  if (info.error) el(q, 'p', info.error);
  if (info.pending) {
    el(
      q,
      'p',
      'Version ' + info.pending + ' is ready. Save your work and close Outpace to install it.',
    );
    btn(row(q), 'Install and restart', () => rpc('restart'), 'accent');
    btn(row(q), 'Cancel installation and notify me instead', () => updatePanel('cancel'));
  } else if (info.sha256) {
    el(q, 'p', 'Version ' + info.latest + ' · ' + Math.ceil(info.size / 1048576) + ' MiB');
    btn(row(q), 'Download and install on exit', () => updatePanel('download'), 'accent');
  } else if (mode === 'check') el(q, 'p', 'No newer signed Windows release found.');
  btn(row(q), 'Check now', () => updatePanel('check'));
  btn(row(q), 'Done', () => {
    $('modal').close();
    if (!doc && !locked()) return home();
  });
}
const expandedProjects = new Set();
const projectCache = new Map();
let pictureQueue = Promise.resolve();
function projectPreview(button, item, key) {
  const fallback = el(button, 'span', item.board ? 'STEP' : '◇', 'projectIcon');
  if (!item.picture) return;
  const cacheKey = JSON.stringify([key, item.picture]);
  const visible = () => {
    if (!button.isConnected || !$('modal').open || !button.getClientRects().length) return false;
    const rect = button.getBoundingClientRect(),
      viewport = $('modal').getBoundingClientRect();
    return rect.bottom >= viewport.top - 80 && rect.top <= viewport.bottom + 80;
  };
  const observer = new IntersectionObserver(
    (entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      observer.disconnect();
      pictureQueue = pictureQueue
        .then(async () => {
          if (!visible()) {
            if (button.isConnected) observer.observe(button);
            return;
          }
          let picture = projectCache.get(cacheKey);
          if (!picture) {
            let model;
            do {
              if (!visible()) {
                if (button.isConnected) observer.observe(button);
                return;
              }
              if (request) return observer.observe(button);
              model = await rpc('projectPicture', {
                project: item.project,
                branch: item.branch || 'main',
                picture: item.picture,
              });
              if (model.pending) await wait(100);
            } while (model.pending);
            if (!(model.glb || model.assembly)) return;
            const canvas = document.createElement('canvas');
            const drawn = await previewModel(
              model.glb,
              (parts) =>
                parts.length &&
                guideDrawings(parts)(
                  canvas,
                  { visible: ['model'], added: [], thumbnail: true },
                  144,
                  120,
                ),
              model.assembly,
            );
            if (!drawn) return;
            picture = canvas;
            if (projectCache.size >= 100) projectCache.delete(projectCache.keys().next().value);
            projectCache.set(cacheKey, picture);
          }
          if (button.isConnected) fallback.replaceWith(picture);
        })
        .catch(() => {
          /* Missing or invalid geometry leaves the project icon intact. */
        });
    },
    { root: $('modal'), rootMargin: '80px' },
  );
  observer.observe(button);
}
function projectRow(panel, item) {
  const branch = item.branch || 'main';
  const key = JSON.stringify([item.project, branch]);
  const name = (item.title || item.project) + (branch === 'main' ? '' : ' / ' + branch);
  const active = item.project === doc?.project && branch === doc?.branch;
  const group = el(panel, 'div', null, 'projectGroup');
  if (item.depth) group.style.marginLeft = Math.min(4, item.depth) * 16 + 'px';
  group.dataset.project = item.project;
  const line = row(group);
  const topics = item.threads || [{ id: 'design', title: 'Design', count: 0 }];
  const threads = el(group, 'div', null, 'projectThreads');
  const reveal = (show) => {
    if (show) expandedProjects.add(key);
    else expandedProjects.delete(key);
    threads.hidden = !show;
    toggle.setAttribute('aria-expanded', String(show));
    toggle.title = (show ? 'Hide' : 'Show') + ' chats in ' + name;
    toggle.setAttribute('aria-label', toggle.title);
  };
  const toggle = btn(line, '', () => reveal(threads.hidden), 'projectToggle');
  el(toggle, 'span', '›', 'chevron');
  projectPreview(toggle, item, key);
  const id = projectID(item);
  const select = async (topic) => {
    topic = topic || turns.get(id)?.topic || updates.get(id)?.topic;
    if (active && topic && !updates.has(id) && !turns.has(id)) {
      $('topic').dispatchEvent(new Event('focus'));
      $('topic').value = topic;
      $('topic').dispatchEvent(new Event('change'));
      $('modal').close();
    } else await open('open', { project: item.project, branch }, topic);
  };
  const title = btn(line, '', () => select(), 'projectTitle');
  el(title, 'b', name);
  const detail = item.savedRequest
    ? 'Saved request · Ready to review'
    : item.updated
      ? new Date(item.updated * 1000).toLocaleString()
      : 'Saved design';
  el(title, 'small', detail + ' · ' + topics.length + (topics.length === 1 ? ' chat' : ' chats'));
  el(title, 'small', null, 'jobStatus').dataset.job = id;
  btn(line, 'Stop', () => stopProject(id), 'jobStop').hidden = !turns.has(id);
  if (active) title.setAttribute('aria-current', 'true');
  else if (!turns.size)
    btn(line, 'Trash', async () => {
      await rpc('trash', { project: item.project, branch, title: item.title || item.project });
      await home();
    });
  for (const topic of topics) {
    const b = btn(threads, topic.title, () => select(topic.id));
    b.dataset.topic = topic.id;
    if (topic.count) el(b, 'small', topic.count);
    if (active && $('topic').value === topic.id) b.setAttribute('aria-current', 'true');
  }
  reveal(expandedProjects.has(key));
}
function addProjectTopics(result) {
  const menu = $('topic');
  for (const opt of [...menu.options]) if (opt.dataset.extra) opt.remove();
  const labels = new Map((result.customChats || []).map((c) => [c.id, c.name]));
  for (const m of result.messages || []) {
    if (m.topic && (!labels.has(m.topic) || !labels.get(m.topic)))
      labels.set(m.topic, m.threadTitle);
  }
  for (const [id, name] of labels) {
    if ([...menu.options].some((opt) => opt.value === id)) continue;
    const opt = new Option(name || (id.startsWith('custom-') ? 'Project chat' : id), id);
    opt.dataset.extra = 'true';
    opt.dataset.title = opt.text;
    menu.add(opt);
  }
}

async function home(resume = false) {
  library = await rpc('init');
  if (initial) {
    initial = false;
    return open('openFile', { initial: true });
  }
  if (resume && library.projects[0]?.savedRequest) {
    return open('open', {
      project: library.projects[0].project,
      branch: library.projects[0].branch || 'main',
    });
  }
  const p = modal('Projects'),
    r = row(p);
  btn(r, '+ New project', () => nameDialog(), 'accent');
  btn(r, 'Open .mccad or STEP…', () => open('openFile'));
  btn(r, 'Shared projects', sharePanel);
  const update = btn(r, 'Updates', () => updatePanel());
  const version = await rpc('updates', { mode: 'state' });
  if (version.pending) update.textContent = 'Update ready · ' + version.pending;
  else if (version.sha256) update.textContent = 'Update available';
  if (library.trash.length)
    btn(r, 'Trash (' + library.trash.length + ')', () => {
      const panel = modal('Trash');
      for (const item of library.trash)
        card(panel, item.title || item.id, 'Restore project', async () => {
          await rpc('undelete', { project: item.id.split('/')[1], branch: item.id.split('/')[2] });
          await home();
        });
    });
  btn(r, 'Sensor fixture', () => open('new', { fixture: true }));
  const account = row(p);
  el(account, 'p', connection.status);
  btn(account, 'Manage connection', accountPanel);
  btn(account, 'Connect external agent…', () => agentSetup());
  if (library.projects.length) {
    el(p, 'h3', 'Your projects');
    if (turns.size) {
      if (projectOrder)
        library.projects.sort(
          (a, b) => (projectOrder.get(projectID(a)) ?? -1) - (projectOrder.get(projectID(b)) ?? -1),
        );
      projectOrder = new Map(library.projects.map((item, i) => [projectID(item), i]));
    }
    for (const item of library.projects) projectRow(p, item);
    updateJobs();
  }
  el(p, 'h3', 'Examples');
  for (const item of library.examples)
    card(p, item.title, item.description, () => open('new', { example: item.id }));
}
async function publishSelection() {
  if (presented || locked() || !doc || request || document.hidden || page !== 'Model') return;
  const revision = doc.view?.revision === doc.revision ? doc.revision : null;
  await rpc('selection', { title: doc.title, run: doc.run, revision, part: selected });
}
async function open(action, args = {}, topic) {
  const result = await rpc(action, args);
  if (!result) return;
  if (result.blocked) {
    const q = modal('Assembly check');
    el(q, 'p', result.blocked.summary || 'Check the selected versions.');
    details(q, 'Details', result.blocked).open = true;
    return;
  }
  if (action === 'merge' && result.conflicts) return resolveBranch(args, result.conflicts);
  const changed = doc?.project !== result.project || doc?.branch !== result.branch;
  const previousTopic = $('topic').value;
  if (changed && doc) {
    const prior = turns.get(projectID());
    if ((!prior || prior.guide) && ($('prompt').value || strokes.length))
      drafts.set(projectID(), { text: $('prompt').value, topic: previousTopic, strokes, pinned });
    else drafts.delete(projectID());
  }
  const pendingJob = turns.get(projectID(result));
  const update = updates.get(projectID(result));
  const draft = drafts.get(projectID(result));
  topic = topic || pendingJob?.topic || update?.topic || draft?.topic;
  addProjectTopics(result);
  if (!changed && [...$('topic').options].some((opt) => opt.value === previousTopic))
    $('topic').value = previousTopic;
  if (changed) {
    pinned = false;
    $('topic').value = topic || Object.keys(result.codexDrafts || {})[0] || 'design';
    if (!$('topic').value) $('topic').value = 'design';
    $('prompt').rows = 3;
    $('prompt').value = '';
    strokes = [];
    $('draw').textContent = 'Sketch';
  }
  if (topic && [...$('topic').options].some((o) => o.value === topic)) $('topic').value = topic;
  doc = result;
  updates.delete(projectID());
  updateJobs();
  presented = false;
  if (changed || action === 'chat') restoreRequest();
  if (changed && draft && draft.topic === $('topic').value) {
    $('prompt').value = draft.text;
    strokes = draft.strokes;
    pinned = draft.pinned;
    $('draw').textContent = strokes.length ? 'Sketch ✓' : 'Sketch';
    drafts.delete(projectID());
  }
  if (action !== 'chat') {
    finish();
    $('stop').hidden = true;
    document.body.classList.remove('busy');
  }
  selected = null;
  $('modal').close();
  $('title').textContent =
    doc.title + (doc.branch && doc.branch !== 'main' ? ' / ' + doc.branch : '');
  $('save').disabled = !doc.revision || doc.board;
  messages();
  await show('Model');
  $('legend').textContent =
    doc.view?.glb || doc.board ? '' : 'Start with a sketch, edit a solid, or describe your design.';
  if (!gpu)
    gpu = viewer($('graphics'), (id, name, box) => {
      selected = id;
      setTimeout(() => {
        if (!window.OUTPACE_TEST) publishSelection().catch((e) => status(e.message));
      }, 100);
      $('legend').textContent =
        (name || 'Overall') +
        '   ·   ' +
        box +
        ' mm\nDrag to orbit   ·   Right-drag to pan   ·   Scroll to zoom';
    });
  previewNumber++;
  await gpu.load(pendingJob?.preview ? { view: pendingJob.preview } : doc);
  if (action === 'chat' && !doc.generatedGuideRun && doc.view?.glb) {
    const last = doc.messages.findLast((m) => m.role === 'assistant' && m.cadRun === doc.run);
    if (last) focusParts(subject(last.text));
  }
  resumeTurn();
  if (update?.error) status(update.error);
  if (action === 'chat' && doc.generatedGuideRun && doc.generatedGuideRun === doc.run) {
    await show('Make');
    status('Build guide saved.');
  }
  playback();
  if (doc.reconnect)
    await connect('codex', null, {
      issue: 'login',
      status: 'Your ChatGPT session ended. Sign in to review your saved request.',
    });
}
function messages() {
  const p = $('messages');
  p.replaceChildren();
  const all = doc.messages || [],
    topic = $('topic').value;
  for (const option of $('topic').options) {
    const n = all.filter((m) => (m.topic || 'design') === option.value).length;
    option.textContent =
      (option.dataset.title || option.value[0].toUpperCase() + option.value.slice(1)) +
      (n ? ' (' + n + ')' : '');
  }
  const visible = all.filter((m) => (m.topic || 'design') === topic);
  if (!visible.length && !savedRequest()) {
    el(p, 'h2', 'What are you building?');
    el(
      p,
      'p',
      'Include dimensions, materials and constraints. Review generated options before applying one.',
    );
    card(
      p,
      'Try a plate with a mounting hole',
      'Fill the message with an editable example.',
      () => {
        $('prompt').value = 'Design an 80 x 45 x 8 mm plate with a 6 mm hole';
        $('prompt').focus();
      },
    );
  }
  for (const m of visible) {
    const top = row(p);
    el(top, 'small', m.role === 'user' ? 'You' : 'Outpace');
    btn(
      top,
      'Copy',
      async () => {
        await navigator.clipboard.writeText(m.text);
        status('Copied');
      },
      'mini',
    );
    if (m.role === 'user')
      btn(
        top,
        'Edit and resend',
        () => {
          if ($('prompt').value.trim()) throw Error('Finish your current draft first.');
          $('prompt').value = m.text;
          $('prompt').focus();
        },
        'mini',
      );
    const legacy = m.role === 'assistant' ? m.text.indexOf('\nError executing tool ') : -1;
    el(p, 'div', legacy > 0 ? m.text.slice(0, legacy) : m.text, 'message ' + m.role);
    if (legacy > 0) details(p, 'Some tool attempts failed · View details', m.text.slice(legacy));
    if (m.fabricationRun)
      btn(p, 'Open prepared files', async () => {
        await open('view', { run: m.fabricationRun });
        await show('Files');
      });
    if (m.guideRun)
      btn(p, 'Open build guide', async () => {
        await open('view', { run: m.guideRun });
        await show('Make');
      });
    if (m.drawingRun)
      btn(p, 'Review drawings', async () => {
        const result = await rpc('drawingResult', { run: m.drawingRun });
        filesFor(modal('Shop drawings'), /\.(pdf|dxf|svg)$/i, result);
      });
    if (m.cadRun) {
      top.dataset.cad = m.cadRun;
      top.dataset.current = String(m.cadRun === doc.run);
      const available = doc.runs?.includes(m.cadRun);
      btn(
        p,
        available ? (m.iteration ? 'View checkpoint' : 'Inspect design') : 'CAD waiting for sync',
        async () => {
          await open('view', { run: m.cadRun });
          focusParts(subject(m.text));
        },
      ).disabled = !available;
    }
    if (validReplay(m.turnReplay)) btn(p, 'Replay turn', () => turnReplay(m.turnReplay));
    if (m.details?.event === 'subsystem_suggestions')
      btn(p, 'Work in parallel…', () => parallelReview(m.details.suggestions));
    if (m.work?.wiringRun)
      btn(p, 'Review cable paths and mounts', async () => {
        await open('view', { run: m.work.wiringRun });
        await show('Electrical');
      });
    if (m.work?.interactiveStudy)
      btn(p, 'Open study', () => show('Simulate', JSON.parse(m.work.interactiveStudy)));
    if (m.details?.event === 'agent_visual' && m.details.html) {
      btn(p, m.details.title || 'Open illustration', () => illustration(m.details));
    }
    if (m.work?.fields?.length) {
      const r = el(p, 'div', null, 'receipt');
      for (const f of m.work.fields) {
        el(r, 'small', f.label);
        el(r, 'div', f.value);
      }
    }
    if (m.details || m.work) details(p, 'Details', m.details || m.work);
  }
  if (savedRequest())
    el(p, 'p', 'Your saved request is ready. Review it below, then choose Send.', 'recovery');
  p.scrollTop = p.scrollHeight;
}
function illustration(item) {
  const panel = modal(item.title || 'Illustration');
  const frame = document.createElement('iframe');
  frame.setAttribute('sandbox', 'allow-scripts');
  frame.referrerPolicy = 'no-referrer';
  frame.title = item.title || 'Illustration';
  frame.srcdoc =
    '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; script-src &apos;unsafe-inline&apos;; style-src &apos;unsafe-inline&apos;; img-src data: blob:; form-action &apos;none&apos;; base-uri &apos;none&apos;">' +
    item.html;
  // Apply the sandbox before the browser creates the frame's initial document.
  panel.appendChild(frame);
  return frame;
}
async function send() {
  const text = $('prompt').value.trim();
  if (!text) return;
  if (!doc) {
    const drawing = strokes;
    await open('new', { title: text.slice(0, 60) });
    $('prompt').value = text;
    strokes = drawing;
  }
  if (strokes.length && $('provider').value === 'demo')
    throw Error(
      'The offline plate exercise takes text only. Use Sketch to extrude a closed profile, or choose an AI client. Your drawing is still attached.',
    );
  await open('chat', {
    text,
    provider: $('provider').value,
    quality: $('quality').value,
    topic: $('topic').value,
    retry: savedRequest()?.id,
    selection: selected || savedRequest()?.selection || null,
    strokes,
    agent: $('agent').checked,
  });
  if (doc.sendError) {
    status(doc.sendError);
    return;
  }
  $('prompt').value = '';
  $('prompt').rows = 3;
  if (!pinned) {
    strokes = [];
    $('draw').textContent = 'Sketch';
  }
}
async function extrude(width, thickness) {
  if (!strokes.length) throw Error('Draw a closed profile first.');
  await open('extrude', { width, thickness, strokes, label: 'Sketch extrusion' });
  strokes = [];
  $('draw').textContent = 'Sketch';
}
function sketch() {
  const p = modal('Sketch for the next message'),
    c = el(p, 'canvas');
  c.id = 'sketch';
  c.width = 960;
  c.height = 600;
  const ctx = c.getContext('2d'),
    r = row(p),
    color = chooser(
      r,
      ['blue', 'green', 'red'].map((x) => [x, x]),
    );
  function repaint() {
    ctx.clearRect(0, 0, 960, 600);
    ctx.lineWidth = 3;
    ctx.lineCap = 'round';
    for (const s of strokes) {
      ctx.beginPath();
      ctx.strokeStyle = s.color;
      for (const xy of s.points) ctx.lineTo(...xy);
      ctx.stroke();
    }
    $('draw').textContent = strokes.length ? 'Sketch ✓' : 'Sketch';
  }
  const point = (e) => [
    Math.round((e.offsetX * 960) / c.clientWidth),
    Math.round((e.offsetY * 600) / c.clientHeight),
  ];
  c.onpointerdown = (e) => {
    if (strokes.length >= 128) return;
    c.setPointerCapture(e.pointerId);
    strokes.push({ tool: 'pen', color: color.value, points: [point(e)] });
  };
  c.onpointermove = (e) => {
    if (c.hasPointerCapture(e.pointerId) && strokes.at(-1).points.length < 2048) {
      strokes.at(-1).points.push(point(e));
      repaint();
    }
  };
  btn(r, 'Undo', () => {
    strokes.pop();
    repaint();
  });
  btn(r, 'Clear', () => {
    strokes = [];
    repaint();
  });
  const pinLabel = el(r, 'label', 'Keep attached ');
  const pin = el(pinLabel, 'input');
  pin.type = 'checkbox';
  pin.checked = pinned;
  pin.onchange = () => {
    pinned = pin.checked;
  };
  btn(r, 'Done', () => $('modal').close(), 'accent');
  if (doc && !doc.revision && !doc.board) {
    el(
      p,
      'p',
      'Draw a closed profile to preview a solid directly. The outside width sets the scale.',
    );
    const dims = row(p);
    function dimension(label, value) {
      const f = el(el(dims, 'label', label + ' (mm) '), 'input');
      f.type = 'number';
      f.min = 0.01;
      f.step = 'any';
      f.value = value;
      f.style.width = '90px';
      return f;
    }
    const width = dimension('Width', 80),
      thickness = dimension('Thickness', 6);
    btn(dims, 'Extrude', () => extrude(+width.value, +thickness.value), 'accent');
  }
  repaint();
}
// CAD history is ordered by the conversation, never by local download times.
function stageList() {
  const known = new Set(doc?.runs || []);
  return (doc?.stages || []).filter((s) => s.available && known.has(s.id));
}
function stageBar() {
  const list = stageList(),
    i = list.findIndex((s) => s.id === doc.run),
    bar = $('stages');
  bar.replaceChildren();
  const waiting = (doc.stages || []).filter((s) => !s.available).length;
  if (waiting)
    el(bar, 'small', waiting + ' CAD preview' + (waiting === 1 ? '' : 's') + ' waiting for sync');
  if (list.length < 2 || i < 0 || doc.board) return;
  const selectStage = async (j) => {
    await open('view', { run: list[j].id });
    const msg = [...$('messages').querySelectorAll('[data-cad]')].find(
      (e) => e.dataset.cad === doc.run,
    );
    msg?.scrollIntoView({ block: 'center' });
  };
  btn(bar, '‹', () => selectStage(i - 1)).disabled = i === 0;
  const menu = chooser(
    bar,
    list.map((s, j) => [s.id, j + 1 + ' / ' + list.length + ' · ' + s.label]),
  );
  menu.selectedIndex = i;
  menu.onchange = run(() => selectStage(menu.selectedIndex));
  btn(bar, '›', () => selectStage(i + 1)).disabled = i === list.length - 1;
  if (i < list.length - 1) btn(bar, 'Latest', () => selectStage(list.length - 1));
  if (i > 0 && doc.view?.glb) btn(bar, 'Changes', () => compareStages(list[i - 1].id));
}
function subject(text) {
  const tokens = (s) =>
    String(s)
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .filter(Boolean)
      .map((x) => (x.length > 3 ? x.replace(/([^s])s$/, '$1') : x));
  const body = ' ' + tokens(text).join(' ') + ' ';
  return gpu
    .ids()
    .filter((name) => {
      const words = tokens(name);
      while (words.length > 1 && /^\d+$/.test(words.at(-1))) words.pop();
      return words.join('').length >= 3 && body.includes(' ' + words.join(' ') + ' ');
    })
    .slice(0, 32);
}
function focusParts(ids) {
  if (!ids.length || !gpu.focus(ids)) return false;
  const bar = $('stages');
  bar.replaceChildren();
  el(bar, 'b', ids.length === 1 ? ids[0] : ids.length + ' parts');
  let only = false;
  const toggle = btn(bar, 'Isolate', () => {
    only = !only;
    gpu.focus(ids, only);
    toggle.textContent = only ? 'Show context' : 'Isolate';
  });
  btn(bar, 'Whole model', () => {
    gpu.highlight([]);
    gpu.fit();
    stageBar();
  });
  return true;
}
async function compareStages(id) {
  const current = doc,
    before = await rpc('drawingResult', { run: id });
  if (current !== doc || !before.glb) throw Error('Open the previous 3D result first.');
  const after = gpu.signatures();
  await gpu.load({ view: before });
  const prior = gpu.signatures(),
    touched = [...new Set([...prior.keys(), ...after.keys()])].filter(
      (k) => prior.get(k) !== after.get(k),
    );
  const added = touched.filter((k) => !prior.has(k)),
    removed = touched.filter((k) => !after.has(k));
  presented = true;
  const bar = $('stages');
  bar.replaceChildren();
  $('options').replaceChildren();
  let full = false,
    mode = 1;
  const draw = async (i) => {
    mode = i;
    const old = i === 0 || (i === 1 && removed.length && removed.length === touched.length);
    await gpu.load(old ? { view: before } : current);
    if (i === 1) gpu.highlight(touched);
    if (touched.length && !full) {
      gpu.focus(touched);
      if (i !== 1) gpu.highlight([]);
    }
    $('legend').textContent = touched.length
      ? added.length +
        ' added · ' +
        removed.length +
        ' removed · ' +
        (touched.length - added.length - removed.length) +
        ' changed'
      : 'Same geometry and placement';
    buttons.forEach((b, j) => b.classList.toggle('accent', i === j));
  };
  const buttons = ['Before', 'Changes', 'After'].map((label, i) => btn(bar, label, () => draw(i)));
  const toggle = btn(bar, 'Whole model', () => {
    full = !full;
    toggle.textContent = full ? 'Focus changes' : 'Whole model';
    return draw(mode);
  });
  btn(bar, 'Done', () => show('Model'));
  await draw(1);
}
function validReplay(r) {
  return (
    Array.isArray(r?.loads) &&
    r.loads.length > 0 &&
    r.loads.length <= 8 &&
    new Set(r.loads).size === r.loads.length &&
    r.loads.every((k) => typeof k === 'string') &&
    Number.isInteger(r.retained) &&
    r.retained >= 0 &&
    r.retained === r.loads.length - Object.keys(r.first_exit_s || {}).length &&
    Array.isArray(r.frames) &&
    r.frames.length >= 2 &&
    r.frames.length <= 180 &&
    r.frames.every(
      (f, i) =>
        Array.isArray(f) &&
        f.length === 2 + r.loads.length * 3 &&
        f.every((n) => Number.isFinite(n) && Math.abs(n) < 1e7) &&
        (i === 0 ? f[0] === 0 : f[0] > r.frames[i - 1][0]),
    ) &&
    r.frames.at(-1)[0] >= 0.05 &&
    r.frames.at(-1)[0] <= 10
  );
}
let playbackToken = 0;
async function turnReplay(r) {
  if (!validReplay(r)) throw Error('This recording needs a new simulation.');
  await open('view', { run: r.run });
  presented = true;
  $('options').replaceChildren();
  const bar = $('stages');
  bar.replaceChildren();
  const end = r.frames.at(-1)[0],
    slider = el(bar, 'input'),
    clock = el(bar, 'b');
  slider.type = 'range';
  slider.min = 0;
  slider.max = end;
  slider.step = 0.001;
  function seek(t) {
    slider.value = t;
    clock.textContent = t.toFixed(2) + ' s';
    gpu.replay(r, t);
    $('legend').textContent =
      r.retained +
      ' / ' +
      r.loads.length +
      ' retained · ' +
      r.direction +
      ' turn · ' +
      r.speed +
      ' m/s · ' +
      r.radius +
      ' m radius\nOrange = rolling load · Red = exited support';
  }
  let playing = false;
  const pause = () => {
    playbackToken++;
    playing = false;
    play.textContent = 'Play';
  };
  slider.oninput = () => {
    pause();
    seek(+slider.value);
  };
  const play = btn(bar, 'Play', () => {
    if (playing) return pause();
    playing = true;
    play.textContent = 'Pause';
    const id = ++playbackToken,
      start = performance.now(),
      offset = +slider.value >= end ? 0 : +slider.value;
    const frame = (now) => {
      if (id !== playbackToken || !play.isConnected || page !== 'Model') return;
      const t = Math.min(end, offset + (now - start) / 1000);
      seek(t);
      if (t < end) requestAnimationFrame(frame);
      else pause();
    };
    requestAnimationFrame(frame);
  });
  btn(bar, 'Done', () => show('Model'));
  seek(0);
}
function conductors(p, plan) {
  const routes = plan.routes || [];
  el(p, 'h3', 'Trace a wire');
  if (plan.repair) details(p, 'Reroute checks', plan.repair).open = true;
  for (const r of routes) {
    const box = el(p, 'div', null, 'receipt');
    el(box, 'b', r.net + ' · ' + r.start_pin + ' → ' + r.end_pin);
    el(
      box,
      'p',
      [
        r.length_mm != null ? Number(r.length_mm).toFixed(1) + ' mm' : '',
        r.blocked,
        ...(r.review || []),
        ...(r.motion_flags || []),
      ]
        .filter(Boolean)
        .join(' · '),
    );
    const path = r.trace_mm || r.waypoints_mm;
    if (!path?.length) continue;
    const pads = (plan.mounts || []).filter((m) => m.cable === r.name),
      ids = [
        plan.additions?.[r.name],
        r.from_part,
        r.to_part,
        ...pads.map((m) => plan.additions?.[m.name]),
      ].filter(Boolean);
    const inspectWire = async (index = 0) => {
      await show('Model');
      presented = true;
      $('options').replaceChildren();
      const bar = $('stages');
      bar.replaceChildren();
      const input = el(bar, 'input');
      input.type = 'range';
      input.min = 0;
      input.max = path.length - 1;
      input.value = index;
      let isolated = false;
      const point = () => {
        gpu.highlight(ids, isolated ? ids : null);
        gpu.trace(path, +input.value);
        $('legend').textContent =
          r.net +
          ' · point ' +
          (+input.value + 1) +
          ' of ' +
          path.length +
          ' · ' +
          pads.length +
          ' tie points\n' +
          path[input.value].map((n) => n.toFixed(1)).join(', ') +
          ' mm';
      };
      input.oninput = point;
      const isolate = btn(bar, 'Isolate', () => {
        isolated = !isolated;
        isolate.textContent = isolated ? 'Show context' : 'Isolate';
        point();
      });
      if (r.trace_mm && /^wire_\d{3}$/.test(r.name))
        btn(bar, 'Try reroute here', async () => {
          await open('repairWire', { run: doc.run, wire: r.name, point: +input.value });
          await show('Electrical');
        });
      btn(bar, 'Done', () => show('Electrical'));
      point();
    };
    btn(box, 'Trace in 3D', () => inspectWire());
    for (const pad of pads) {
      const at = pad.center_mm;
      if (at)
        btn(box, pad.name + ' · ' + pad.host, () =>
          inspectWire(
            path.reduce(
              (i, v, j) =>
                Math.hypot(...v.map((x, k) => x - at[k])) <
                Math.hypot(...path[i].map((x, k) => x - at[k]))
                  ? j
                  : i,
              0,
            ),
          ),
        );
    }
  }
}
function draftChat(text) {
  const input = $('prompt');
  input.value = (input.value.trim() ? input.value + '\n' : '') + text;
  input.rows = 6;
  input.focus();
}
function parallelReview(suggestions = []) {
  const p = modal('Work in parallel');
  el(
    p,
    'p',
    'Each subsystem gets a separate chat. Outpace checks the proposals together and asks each chat to revise. This runs multiple AI requests after you send the draft.',
  );
  const jobs = el(p, 'div'),
    rows = [];
  const addJob = (name = '', purpose = '') => {
    const r = row(jobs),
      a = field(r, 'Subsystem', name),
      b = field(r, 'Goal', purpose);
    rows.push([a, b]);
    btn(r, 'Remove', () => r.remove(), 'mini');
  };
  for (const item of suggestions.slice(0, 4))
    addJob(item.name || item.title, item.purpose || item.goal);
  while (rows.length < 2) addJob();
  btn(p, 'Add subsystem', () => addJob());
  const goal = field(row(p), 'Together', ''),
    constraints = el(p, 'textarea');
  constraints.placeholder =
    'Optional shared limits, one per line. Example\nLimit: mass | kg | 12 | sum\nTiming: 100\nHold out: run_3';
  btn(
    p,
    'Insert editable request',
    () => {
      const jobs = rows
        .filter(([a]) => a.isConnected)
        .map(([a, b]) => [a.value.trim(), b.value.trim()]);
      if (
        jobs.length < 2 ||
        jobs.length > 4 ||
        jobs.some(([a, b]) => !a || a.includes(':') || !b) ||
        !goal.value.trim()
      )
        throw Error('Add two to four named goals and a shared goal.');
      if ($('prompt').value.trim()) throw Error('Finish the current draft first.');
      $('modal').close();
      draftChat(
        [
          '/parallel',
          ...jobs.map(([a, b]) => a + ': ' + b),
          'Together: ' + goal.value.trim(),
          constraints.value.trim(),
        ]
          .join('\n')
          .trim(),
      );
    },
    'accent',
  );
}
async function subsystemPanel() {
  const panel = modal('Subsystems and copies');
  const run = doc.run,
    link = doc.designLink;
  if (link) {
    btn(row(panel), 'Back to ' + (link.parentTitle || 'parent design'), () =>
      open('open', { project: link.project, branch: link.branch }),
    );
    if (link.kind === 'subsystem' || link.submittedRuns) {
      const aim = field(row(panel), 'Review goal', link.reviewGoals?.goal || link.purpose || '');
      const submitted = link.submittedRuns?.includes(run);
      btn(row(panel), submitted ? 'Withdraw submission' : 'Submit this version for review', () =>
        open('subsystem', { run, operation: submitted ? 'withdraw' : 'submit', goal: aim.value }),
      );
    }
  }
  el(panel, 'h3', 'Start a separate design chat');
  el(
    panel,
    'p',
    'Copy this CAD version without changing the original. A subsystem can be submitted for assembly review.',
  );
  const title = field(row(panel), 'Name', ''),
    goal = field(row(panel), 'Goal', '');
  const actions = row(panel);
  for (const [operation, label] of [
    ['subsystem', 'Create subsystem'],
    ['prototype', 'Copy as prototype'],
  ]) {
    btn(actions, label, async () => {
      if (!title.value.trim() || !goal.value.trim()) throw Error('Enter a name and goal.');
      await open('subsystem', { run, operation, title: title.value, goal: goal.value });
      draftChat(goal.value);
    });
  }
  const data = await rpc('subsystem', { run, operation: 'list' });
  if (!data.choices.length) return;
  el(panel, 'h3', 'Submitted versions');
  const selections = [];
  for (const item of data.choices) {
    const line = row(panel),
      box = el(line, 'input');
    box.type = 'checkbox';
    el(line, 'b', item.title);
    el(line, 'span', item.goal || item.pin.run.slice(0, 8));
    selections.push([box, item.pin]);
  }
  btn(
    panel,
    'Check together and open candidate',
    () =>
      open('subsystem', {
        run,
        operation: 'combine',
        selections: selections.filter(([box]) => box.checked).map(([, pin]) => pin),
      }),
    'accent',
  );
}
async function teamPanel() {
  const p = modal('Check subsystems together');
  const data = await rpc('teamVersions'),
    selected = [];
  if (!data.drafts.length)
    el(
      p,
      'p',
      'No subsystem versions at this revision. Create a subsystem draft from this assembly first.',
    );
  for (const item of data.drafts) {
    const r = row(p),
      choice = el(r, 'input');
    choice.type = 'checkbox';
    selected.push([item.draft, choice]);
    el(r, 'b', item.title);
    el(r, 'small', item.state);
    const operation = item.state === 'submitted' ? 'withdraw' : 'submit';
    btn(r, operation === 'submit' ? 'Submit to team' : 'Withdraw', async () => {
      if (
        !confirm(
          operation === 'submit'
            ? 'Share this version with the project team?'
            : 'Withdraw this submission?',
        )
      )
        return;
      await rpc('teamVersions', { operation, draft: item.draft });
      await teamPanel();
    });
    details(p, 'Goals', item.goals);
  }
  if (selected.length)
    btn(
      p,
      'Check selected versions',
      async () => {
        const drafts = selected.filter(([_, box]) => box.checked).map(([id]) => id);
        if (!drafts.length) throw Error('Choose at least one version.');
        const out = await rpc('teamVersions', { operation: 'combine', drafts });
        details(p, out.summary || 'Combined fit and motion checks', out).open = true;
      },
      'accent',
    );
}
async function printerPanel() {
  const p = modal('Printer apps and team workshop');
  for (const [vendor, title] of [
    ['bambu', 'Bambu Studio'],
    ['preform', 'Formlabs PreForm'],
  ]) {
    const section = el(p, 'div', null, 'receipt');
    el(section, 'h3', title);
    const info = el(section, 'p'),
      controls = row(section);
    const update = async (action) => {
      const res = await rpc('printerSetup', {
        device: { vendor, action, confirm: ['connect', 'forget'].includes(action) },
      });
      info.textContent = [
        res.saved ? 'Connected on this PC' : 'Setup optional',
        res.label,
        res.connection,
        res.detail,
        res.sample,
      ]
        .filter(Boolean)
        .join(' · ');
      controls.replaceChildren();
      btn(controls, 'Check setup', () => update('check'));
      btn(controls, res.saved ? 'Forget setup' : 'Connect with sample', () => {
        if (
          confirm(
            res.saved
              ? 'Remove saved printer setup on this PC?'
              : 'Check a local sample and save these settings? Nothing will print.',
          )
        )
          return update(res.saved ? 'forget' : 'connect');
      });
      btn(controls, 'Get ' + title, () => rpc('clientHelp', { provider: vendor }));
      if (doc.run)
        btn(controls, 'Prepare in chat', () => {
          $('modal').close();
          draftChat('Prepare the current model for printing with ' + title + '.');
        });
    };
    await update('status');
  }
  el(p, 'h3', 'Import workshop');
  const src = el(p, 'textarea');
  src.placeholder = 'GitHub repository URL or workshop JSON';
  const result = el(p, 'div');
  btn(p, 'Preview machines', async () => {
    result.replaceChildren();
    const value = src.value.trim();
    const profile = await rpc(
      'profilePreview',
      value.startsWith('{') ? { data: value } : { url: value },
    );
    el(result, 'p', [profile.source, profile.revision].filter(Boolean).join(' · '));
    table(result, profile.machines);
    btn(
      result,
      'Add these machines',
      async () => {
        const existing = await rpc('equipment');
        const all = new Map(existing.machines.map((m) => [m.id, m]));
        for (const m of profile.machines) all.set(m.id, { width: 220, depth: 220, ...m });
        await rpc('equipment', {
          list: { machines: [...all.values()], selected: existing.selected },
        });
        $('modal').close();
        status('Workshop saved on this PC.');
      },
      'accent',
    );
  });
}
async function formReview(item) {
  const params = { folder: item.folder, run: item.run };
  const r = await rpc('formReview', params);
  const p = modal('Review Formlabs build');
  el(p, 'h3', r.label + ' · ' + r.serial);
  el(p, 'p', r.summary);
  const img = el(p, 'img');
  img.style.maxWidth = '100%';
  img.src = 'data:image/png;base64,' + r.picture;
  if (!r.allowed)
    return el(
      p,
      'p',
      r.already_requested
        ? 'Already requested. Check PreForm.'
        : 'Resolve the flagged issues before queuing.',
    );
  const approve = btn(p, 'Request queue approval…', async () => {
    approve.disabled = true;
    const result = await rpc('formReview', { ...params, queue: true, serial: r.serial });
    if (result) details(p, 'Queue result', result).open = true;
    else approve.disabled = false;
  });
}
function model() {
  stageBar();
  const p = $('options');
  p.replaceChildren();
  $('camera').querySelector('input').value = 0;
  if (doc.options?.length) {
    const s = chooser(
      p,
      doc.options.map((o) => [o.id, o.label]),
    );
    s.value = doc.run;
    s.onchange = run(() => open('view', { run: s.value }));
    const choice = doc.options.find((o) => o.id === doc.run);
    if (choice && !choice.ready) btn(p, 'Review checks', () => show('Checks'));
    btn(p, 'Apply option', () => open('apply', { id: choice.id }), 'accent').disabled =
      !choice?.ready;
  } else if (doc.board) btn(p, 'Move part…', placement, 'accent');
  else if (doc.view?.source?.kind === 'example')
    btn(p, 'Edit assembly', () => open('assembly', { run: doc.run }), 'accent');
  else btn(p, doc.revision ? 'Edit design' : 'Create solid', () => show('Edit'), 'accent');
  if (doc.run && !doc.board) btn(p, 'Assembly guide', () => show('Make'));
  if (doc.view?.glb || doc.assembly)
    btn(p, 'Focus part…', () => {
      const panel = modal('Focus a part'),
        search = field(panel, 'Find', ''),
        items = el(panel, 'div');
      const refresh = () => {
        items.replaceChildren();
        const names = gpu
          .ids()
          .filter((k) => String(k).toLowerCase().includes(search.value.toLowerCase()));
        for (const k of names.slice(0, 100))
          btn(items, k, () => {
            $('modal').close();
            focusParts([k]);
          });
        if (names.length > 100) el(items, 'p', 'Showing the first 100 matches. Refine the search.');
      };
      search.oninput = refresh;
      refresh();
      search.focus();
    });
  if (doc.view?.files?.includes('model.stl'))
    btn(p, 'Print / Export', () => {
      const panel = modal('Mesh files and placements');
      filesFor(panel, /^(model\.(3mf|stl)|source\.json)$/i);
      btn(panel, 'Printer setup', printerPanel);
    });
  if (doc.view) btn(p, 'Export…', () => show('Files'));
}
async function placement() {
  const a = doc.assembly,
    p = modal('Position STEP part'),
    r = row(p);
  const s = chooser(
    r,
    a.items.map((i) => [i.id, i.name + ' · ' + i.id]),
  );
  if (selected) s.value = selected;
  el(p, 'p', 'Translation in millimetres along X, Y and Z');
  const line = row(p),
    fields = ['X', 'Y', 'Z'].map((k) => {
      const f = el(line, 'input');
      f.type = 'number';
      f.placeholder = k;
      f.value = 0;
      f.style.width = '25%';
      return f;
    });
  const board = (op, kw = {}) =>
    rpc('board', { command: { op, view: 'top', revision: a.revision, ...kw } });
  btn(r, 'Undo last move', async () => {
    await board('undo');
    await open('open');
  });
  const out = el(p, 'div');
  btn(line, 'Check path', async () => {
    const target = s.value,
      b = a.items.find((i) => i.id === target).box;
    const pick = await board('click', {
      hits: { [target]: [1, 1] },
      stroke: [[(b[0] + b[3]) / 2, (b[1] + b[4]) / 2]],
    });
    const draft = await board('preview', {
      token: pick.token,
      target,
      delta_mm: fields.map((f) => Number(f.value)),
    });
    const token = draft.id;
    out.replaceChildren();
    el(out, 'pre', json(await board('sweep', { token })));
    btn(
      out,
      'Apply ' + draft.name + ' move (' + draft.delta.join(', ') + ' mm)',
      async () => {
        let state = await board('apply', { token });
        for (
          let i = 0;
          i < 120 &&
          state.revision === a.revision &&
          !['failed', 'cancelled'].includes(state.job?.status);
          i++
        ) {
          await wait(500);
          state = await board('status');
        }
        if (state.revision === a.revision)
          throw Error(state.job?.error || 'Move is pending. Reopen the project to check.');
        await open('open');
      },
      'accent',
    );
  });
}
function edit(p, v) {
  if (v.source?.kind === 'example') {
    btn(p, 'Create editable STEP assembly', () => open('assembly', { run: doc.run }));
    return;
  }
  if (doc.board) {
    btn(p, 'Move part…', placement);
    return;
  }
  el(p, 'h2', 'Parametric design');
  el(p, 'p', 'Edit the model in millimetres. Preview builds a separate option for review.');
  const src = structuredClone(v.source || starter),
    text = el(p, 'textarea', null, 'code');
  text.rows = 16;
  text.value = json(src);
  const shortcuts = el(p, 'div');
  for (const [id, feature] of Object.entries(src.graph?.features || {})) {
    const fields = Object.entries(feature).filter(
      ([k, v]) =>
        typeof v === 'number' || (Array.isArray(v) && v.every((n) => typeof n === 'number')),
    );
    if (!fields.length) continue;
    const r = row(shortcuts);
    r.style.flexWrap = 'wrap';
    el(r, 'b', id);
    for (const [key, value] of fields) {
      const label = el(r, 'label', key + ' '),
        input = el(label, 'input');
      input.value = String(value);
      input.style.width = '120px';
      input.onchange = run(() => {
        const obj = JSON.parse(text.value),
          numbers = input.value.split(',').map(Number);
        if (!numbers.every(Number.isFinite)) throw Error('Use numeric dimensions.');
        obj.graph.features[id][key] = Array.isArray(value) ? numbers : numbers[0];
        text.value = json(obj);
      });
    }
  }
  const r = row(p);
  btn(r, 'Preview changes', () => open('preview', { source: JSON.parse(text.value) }), 'accent');
  btn(r, 'Reset', () => show('Edit'));
  p.insertBefore(shortcuts, text);
  p.insertBefore(r, text);
}
function study(p, model) {
  const saved = doc.messages.filter((m) => m.work?.interactiveStudy).reverse();
  if (!model && saved.length) model = JSON.parse(saved[0].work.interactiveStudy);
  if (!model) {
    el(p, 'h2', 'Simulation');
    el(
      p,
      'p',
      'No simulation saved for this project. Describe what to simulate in chat or start with a template.',
    );
    btn(row(p), 'Open simulation chat', () => {
      $('topic').value = 'simulate';
      $('topic').dispatchEvent(new Event('change'));
      $('prompt').focus();
    });
    el(p, 'h3', 'Templates');
    for (const example of Object.values(models))
      card(p, example.title, example.description, () => show('Simulate', example));
    return;
  }
  const s = chooser(
    row(p),
    Object.entries(models).map(([k, m]) => [k, m.title]),
  );
  const host = el(p, 'div', null, 'study');
  let values;
  function mount(m) {
    model = m;
    host.replaceChildren();
    StudyView.mount(host, m, (state) => {
      values = Object.fromEntries(m.controls.map((c) => [c.id, state[c.id]]));
    });
  }
  s.onchange = () => mount(models[s.value]);
  if (model) {
    const copy = model;
    s.add(new Option('Project study', 'custom'));
    s.value = 'custom';
    s.onchange = () => mount(s.value === 'custom' ? copy : models[s.value]);
  }
  mount(model || models[s.value]);
  btn(
    row(p),
    'Save to project',
    async () => {
      $('topic').value = 'simulate';
      await open('study', { case: { engine: 'interactive', model, values } });
      await show('Simulate', JSON.parse(doc.messages.at(-1).work.interactiveStudy));
    },
    'accent',
  );
  btn(row(p), 'Edit study model…', () => {
    const form = modal('Study controls, calculations and outputs');
    const text = el(form, 'textarea', null, 'code');
    text.rows = 18;
    text.value = json(model);
    btn(
      form,
      'Validate and preview',
      async () => {
        const result = await rpc('simulation', {
          case: { engine: 'interactive', model: JSON.parse(text.value) },
        });
        $('modal').close();
        await show('Simulate', result.model);
      },
      'accent',
    );
  });
  for (const m of saved) {
    card(p, m.work.title, m.work.summary, () =>
      show('Simulate', JSON.parse(m.work.interactiveStudy)),
    );
  }
}
async function toolbox(p, filter = '') {
  tools ??= await rpc('tools');
  if (page !== 'Tools') return;
  el(p, 'h2', 'Engineering tools');
  el(
    p,
    'p',
    'Search ' +
      tools.length +
      ' shared tools. Review project, revision and file arguments before running. Some actions change project data or start external jobs.',
  );
  const r = row(p),
    q = el(r, 'input'),
    list = el(r, 'select'),
    body = el(p, 'div');
  q.placeholder = 'Filter by name or description';
  q.value = filter;
  list.style.maxWidth = '60%';
  function choose() {
    body.replaceChildren();
    const t = tools.find((t) => t.name === list.value);
    if (!t) return;
    el(body, 'p', t.description);
    details(body, 'Input schema', t.schema);
    const wrapper = t.schema.properties?.request;
    const schema = wrapper?.$ref
      ? t.schema.$defs[wrapper.$ref.split('/').pop()]
      : wrapper || t.schema;
    const fields = schema.properties || {},
      args = {};
    for (const [key, val] of Object.entries({
      project: doc.project,
      branch: doc.branch,
      run: doc.run,
      revision: doc.revision,
      thread: doc.board ? doc.project : null,
    })) {
      if (val && fields[key]) args[key] = val;
    }
    const required = schema.required || [];
    for (const k of required) if (!Object.hasOwn(args, k)) args[k] = fields[k]?.default ?? null;
    const data = el(body, 'textarea', null, 'code');
    data.rows = 8;
    const inputs = el(body, 'div');
    body.insertBefore(inputs, data);
    function update() {
      data.value = json(wrapper ? { request: args } : args);
    }
    for (const [key, spec] of Object.entries(fields)) {
      const def = spec.$ref ? t.schema.$defs[spec.$ref.split('/').pop()] : spec;
      const type = def.type || def.anyOf?.find((x) => x.type && x.type !== 'null')?.type;
      if (!def.enum && !['string', 'boolean', 'number', 'integer'].includes(type)) continue;
      const r = row(inputs);
      r.classList.add('field');
      const label = el(r, 'label', key.replaceAll('_', ' ') + (required.includes(key) ? ' *' : ''));
      label.title = def.description || '';
      const options = def.enum || (type === 'boolean' ? [true, false] : null);
      const f = options
        ? chooser(r, [['', 'Default'], ...options.map((k) => [String(k), String(k)])])
        : el(r, 'input');
      f.placeholder = String(def.default ?? type);
      f.value = args[key] ?? '';
      f.oninput = () => {
        if (!f.value) delete args[key];
        else
          args[key] =
            type === 'boolean'
              ? f.value === 'true'
              : ['number', 'integer'].includes(type)
                ? Number(f.value)
                : f.value;
        update();
      };
    }
    if (t.name === 'run_simulator') args.case = { engine: 'interactive', template: 'gearbox' };
    update();
    data.oninput = () => {
      inputs.hidden = true;
    };
    el(body, 'small', 'Review the full arguments above. Manual edits take precedence.');
    const actions = row(body),
      out = el(body, 'pre');
    btn(
      actions,
      'Run ' + t.name,
      async () => {
        const args = JSON.parse(data.value);
        out.textContent = json(await rpc('tool', { name: t.name, args }));
      },
      'accent',
    );
    btn(actions, 'Reload project', () => open('open'));
  }
  function search() {
    list.replaceChildren();
    for (const t of tools)
      if ((t.name + ' ' + t.description).toLowerCase().includes(q.value.toLowerCase()))
        list.add(new Option(t.name, t.name));
    choose();
  }
  q.oninput = search;
  list.onchange = choose;
  search();
}
const version = (action, values = {}) => rpc('versions', { request: { action, ...values } });
async function compare(source, review = false, comparison, resolutions) {
  const data = await version(review ? 'review' : 'compare', { source, comparison, resolutions });
  const p = modal(data.title || 'Compare versions');
  if (data.note) el(p, 'p', data.note);
  el(p, 'h3', 'Changes');
  table(p, data.changes);
  const choices = new Map();
  for (const conflict of data.conflicts || []) {
    el(p, 'h3', conflict.path);
    table(p, [conflict]);
    choices.set(
      conflict.path,
      chooser(p, [
        ['', 'Choose a value…'],
        ['target', 'Keep original'],
        ['source', 'Use variation'],
        ['base', 'Use common starting point'],
      ]),
    );
  }
  if (data.blocked) {
    el(p, 'p', 'Resolve the reported geometry issues before applying.');
    details(p, 'Issues', data.issues).open = true;
  } else if (data.ticket) {
    el(
      p,
      'p',
      data.run
        ? 'Review completed · ' + data.checks + ' · ' + data.interferences + ' overlaps'
        : 'Record the reviewed changes in project history.',
    );
    btn(
      row(p),
      data.mode === 'draft' ? 'Save reviewed draft' : 'Apply reviewed changes',
      async () => {
        await version('apply', { ticket: data.ticket, confirm: true });
        await open('open');
      },
      'accent',
    );
  } else
    btn(
      row(p),
      'Review changes',
      () => {
        const entries = Array.from(choices, ([key, field]) => [key, field.value]);
        if (entries.some(([, value]) => !value)) throw Error('Choose a value for every conflict.');
        return compare(source, true, data.comparison, Object.fromEntries(entries));
      },
      'accent',
    );
}
function resolveBranch(options, conflicts) {
  const p = modal('Resolve branch differences');
  el(
    p,
    'p',
    'Choose which value to keep for each difference, then review the combined 3D preview before applying it.',
  );
  const choices = new Map();
  for (const change of conflicts) {
    el(p, 'h3', change.path);
    const choice = chooser(row(p), [
      ['', 'Choose a value'],
      ['target', 'Current branch'],
      ['source', options.source],
      ['base', 'Common ancestor'],
    ]);
    choices.set(change.path, choice);
    details(p, 'Compare values', change).open = true;
  }
  btn(
    row(p),
    'Preview merge',
    () => {
      const resolutions = { ...options.resolutions };
      for (const [key, choice] of choices) {
        if (!choice.value) throw Error('Choose a value for each difference.');
        resolutions[key] = choice.value;
      }
      return open('merge', { ...options, resolutions });
    },
    'accent',
  );
}
async function branchPanel(p) {
  const { branches } = await rpc('branches');
  el(p, 'h3', 'Branch · ' + doc.branch);
  const line = row(p);
  const name = el(line, 'input');
  name.placeholder = 'New branch name';
  btn(line, 'Create branch', () =>
    open('fork', { name: name.value.trim(), revision: doc.revision }),
  );
  for (const item of branches) {
    if (item.branch === doc.branch) continue;
    const line = row(p);
    el(line, 'b', item.branch);
    btn(line, 'Switch', () => open('open', { branch: item.branch }));
    if (item.revision !== doc.revision)
      btn(line, 'Preview merge', () =>
        open('merge', {
          base: doc.revision,
          source: item.branch,
          head: item.revision,
          label: 'Merge ' + item.branch + ' into ' + doc.branch,
        }),
      );
  }
  el(
    p,
    'p',
    'Branches start at the saved revision. Each branch has its own conversation. Apply a merge preview to update the current branch.',
  );
}
async function versions(p) {
  const data = await version('list');
  const r = row(p);
  const name = el(r, 'input');
  name.placeholder = 'Name a variation';
  const note = el(r, 'input');
  note.placeholder = 'What should change?';
  btn(
    r,
    'Create variation',
    async () => {
      const run = data.options.some((o) => o.id === doc.run) ? doc.run : undefined;
      const result = await version('create', { name: name.value, note: note.value, run });
      await open('open', { project: result.project, branch: result.branch || 'main' });
    },
    'accent',
  );
  if (data.parent)
    btn(r, 'Ask for review', async () => {
      await version('request_review', { note: note.value });
      await open('open');
    });
  for (const item of data.family) {
    const section = el(p, 'div', null, 'receipt');
    el(section, 'b', item.name + (item.current ? ' · Open' : ''));
    el(section, 'p', [item.displayState, item.purpose, item.effect].filter(Boolean).join(' · '));
    const line = row(section);
    if (!item.current)
      btn(line, 'Open', () =>
        open('open', { project: item.project, branch: item.branch || 'main' }),
      );
    if (data.variations.some((v) => v.project === item.project))
      btn(line, 'Compare with this project', () => compare(item.project));
  }
  el(p, 'h3', 'Revision history');
}
async function inventory(p) {
  const data = await rpc('inventory', { run: doc.run });
  p.replaceChildren();
  const t = el(p, 'table'),
    head = el(t, 'tr');
  for (const title of ['Part', 'Needed', 'On hand', 'Missing', '']) el(head, 'th', title);
  for (const item of data.items) {
    const line = el(t, 'tr');
    el(line, 'td', item.item);
    el(line, 'td', item.required);
    const field = el(el(line, 'td'), 'input');
    field.type = 'number';
    field.min = 0;
    field.step = 1;
    field.style.width = '90px';
    field.value = item.have ?? '';
    field.placeholder = 'Unknown';
    el(line, 'td', item.missing ?? '—');
    btn(el(line, 'td'), 'Save', async () => {
      if (!field.reportValidity()) return;
      await rpc('count', {
        run: doc.run,
        item: item.id,
        pieces: field.value === '' ? null : Number(field.value),
      });
      await inventory(p);
    });
  }
}
function projectTools() {
  return workflows({
    doc,
    btn,
    el,
    field,
    table,
    chooser,
    row,
    show,
    rpc,
    open,
    preview: () => gpu.guideParts(),
    draft: (text) => {
      const input = $('prompt');
      input.value = (input.value.trim() ? input.value + '\n' : '') + text;
      input.focus();
    },
    status,
    focus: async (ids) => {
      await show('Model');
      gpu.highlight(ids);
    },
    ask: async (conceptTask, text, concept) => {
      if ($('provider').value === 'demo') throw Error('Choose a connected AI client first.');
      await open('chat', {
        text,
        conceptTask,
        concept,
        topic: 'options',
        provider: connection.provider,
        quality: $('quality').value,
        version: doc.version,
      });
      if (doc.sendError) throw Error(doc.sendError);
    },
  });
}
function manual(parent, data) {
  const { guide, illustrations: pages } = data,
    steps = guide.steps;
  const parts = gpu.guideParts();
  const upright = guideDrawings(parts),
    underside = guideDrawings(parts, true);
  const book = el(parent, 'div', null, 'manual');
  const rail = el(book, 'div', null, 'stepRail');
  rail.setAttribute('role', 'group');
  rail.setAttribute('aria-label', 'Build steps');
  const page = el(book, 'div', null, 'stepPage');
  const controls = row(page);
  const position = el(controls, 'strong', null, 'grow');
  position.setAttribute('aria-live', 'polite');
  let index = 0;
  const prev = btn(controls, 'Previous', () => select(index - 1));
  const next = btn(controls, 'Next', () => select(index + 1), 'accent');
  const content = el(page, 'div');
  function picture(parent, spec, label, cls, w, h) {
    const canvas = el(parent, 'canvas', null, cls);
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', label);
    try {
      const draw = (spec.underside ?? spec.insert_from === '-Z') ? underside : upright;
      if (draw(canvas, spec, w, h)) return canvas;
    } catch (e) {
      console.warn('Guide drawing', e);
    }
    canvas.remove();
    if (cls === 'stepDrawing')
      el(
        parent,
        'p',
        spec.visible.length
          ? 'Drawing unavailable for these parts.'
          : 'This step has no modeled parts.',
      );
  }
  function select(i) {
    if (i < 0 || i >= steps.length) return;
    rail.children[index].removeAttribute('aria-current');
    index = i;
    const tab = rail.children[i];
    tab.setAttribute('aria-current', 'step');
    const a = rail.getBoundingClientRect(),
      b = tab.getBoundingClientRect();
    if (b.bottom > a.bottom || b.top < a.top)
      rail.scrollTop += b.top - a.top - (a.height - b.height) / 2;
    if (b.right > a.right || b.left < a.left) rail.scrollLeft += b.left - a.left;
    prev.disabled = i === 0;
    next.disabled = i === steps.length - 1;
    const step = steps[i],
      spec = pages[i];
    position.textContent = 'Step ' + (i + 1) + ' of ' + steps.length;
    content.replaceChildren();
    el(content, 'h2', step.title);
    const diagram = el(content, 'div', null, 'stepDiagram');
    const drawing = el(diagram, 'div', null, 'stepArt');
    const kit = el(diagram, 'div', null, 'stepKit');
    for (const item of data.items) {
      if (!step.items.includes(item.id)) continue;
      const ids = item.occurrences.filter((id) => spec.visible.includes(id));
      if (item.occurrences.length && !ids.length) continue;
      const fresh = ids.filter((id) => spec.added.includes(id));
      const part = el(kit, 'div', null, 'stepPart');
      if (ids.length)
        picture(
          part,
          { visible: [fresh[0] || ids[0]], added: fresh.slice(0, 1) },
          item.item,
          'partDrawing',
          144,
          108,
        );
      const label = el(part, 'div');
      el(label, 'b', (ids.length || item.quantity) + ' × ' + item.item);
      if (fresh.length)
        el(label, 'small', (spec.specified ? 'Add ' : 'New in view · ') + fresh.length);
    }
    let flipped = step.underside_up ?? spec.insert_from === '-Z';
    function illustrate(separate) {
      drawing.replaceChildren();
      const image = picture(
        drawing,
        {
          ...spec,
          callouts: step.callouts,
          underside: flipped,
          insert_from: separate ? spec.insert_from : null,
        },
        step.title,
        'stepDrawing',
        1120,
        640,
      );
      if (image) {
        image.dataset.side = flipped ? 'underside' : 'top';
        btn(
          drawing,
          flipped ? 'Show upright' : 'Show underside',
          () => {
            flipped = !flipped;
            illustrate(separate);
          },
          'turnOver',
        );
      }
      if (image && spec.insert_from && (!separate || +image.dataset.arrows))
        btn(drawing, separate ? 'Show fitted' : 'Show placement', () => illustrate(!separate));
    }
    illustrate(true);
    if (step.callouts?.length) {
      const legend = row(content);
      for (const [index, mark] of step.callouts.entries()) {
        const key = el(legend, 'span', null, 'feature');
        el(key, 'b', String(index + 1));
        key.append(mark.label);
      }
    }
    el(content, 'p', step.action, 'instruction');
    const check = el(content, 'p', null, 'stepCheck');
    el(check, 'strong', 'Check  ');
    check.append(step.check);
    if (step.tools?.length) el(content, 'p', 'Tools · ' + step.tools.join(' · '), 'stepTools');
  }
  const observer = new IntersectionObserver(
    (entries) => {
      for (const { target, isIntersecting } of entries) {
        if (!isIntersecting || !target.isConnected) continue;
        observer.unobserve(target);
        const i = Number(target.dataset.index);
        const canvas = picture(target, pages[i], steps[i].title, 'stepThumbnail', 220, 118);
        if (canvas) target.prepend(canvas);
      }
    },
    { root: rail },
  );
  for (const [i, step] of steps.entries()) {
    const tab = btn(rail, '', () => select(i));
    tab.dataset.index = i;
    tab.title = step.title;
    tab.setAttribute('aria-label', 'Step ' + (i + 1) + ' · ' + step.title);
    el(tab, 'span', String(i + 1));
    el(tab, 'div', step.title);
    observer.observe(tab);
  }
  select(0);
}
async function makePanel(p) {
  if (doc.board) {
    el(p, 'p', 'Export individual components from the saved STEP placement.');
    for (const item of doc.assembly.items)
      card(p, item.name, 'Export STL in mm…', () => rpc('mesh', { target: item.id }));
    return;
  }
  if (!doc.run) {
    el(p, 'p', 'Open a 3D result to plan fabrication.');
    return;
  }
  const header = row(p);
  el(header, 'h2', 'Build guide', 'grow');
  let data;
  try {
    data = await rpc('guide', { run: doc.run });
  } catch (e) {
    if (e.stopped || e.locked) throw e;
    el(p, 'p', e.message);
    return;
  }
  if (data.stale) el(p, 'p', data.stale_reason || 'Regenerate for the current parts.');
  const guide = data.guide;
  if (guide) {
    el(header, 'small', data.partial ? 'Partial draft · Steps missing' : 'Draft');
  }
  const intro = el(p, 'div');
  const steps = el(p, 'div');
  if (guide?.steps.length) {
    const toggle = btn(header, 'Preparation & limits', () => {
      intro.hidden = !intro.hidden;
      steps.hidden = !intro.hidden;
      toggle.textContent = intro.hidden ? 'Preparation & limits' : 'Back to steps';
    });
    intro.hidden = true;
    manual(steps, data);
  }
  const progress = el(p, 'p', '');
  progress.setAttribute('role', 'status');
  header.after(progress);
  const generate = btn(
    header,
    guide ? 'Regenerate with AI' : 'Generate guide with AI',
    async () => {
      if ($('provider').value === 'demo') throw Error('Choose a connected AI client first.');
      generate.disabled = true;
      progress.textContent = 'Reading the parts and preparing assembly steps…';
      try {
        const result = await rpc('chat', {
          provider: connection.provider,
          topic: 'assembly',
          guide: true,
          run: doc.run,
          quality: $('quality').value,
          text: 'Generate a build guide for this version.',
        });
        doc = result;
        messages();
        if (result.reconnect) return connect('codex', null, { issue: 'login' });
        if (result.sendError) {
          progress.textContent = result.sendError;
          generate.textContent = 'Retry guide';
          return;
        }
        await show('Make');
        status('Build guide saved.');
      } finally {
        generate.disabled = false;
      }
    },
    guide ? '' : 'accent',
  );
  if (guide) {
    el(intro, 'h3', 'Preparation and limits');
    el(intro, 'p', guide.purpose);
    if (data.partial) el(intro, 'p', 'Partial guide · Review missing steps before use.');
    for (const limit of guide.limits) el(intro, 'p', limit);
    if (guide.supplies.length) el(intro, 'p', 'Supplies · ' + guide.supplies.join(', '));
    const labels = new Map(data.items.map((part) => [part.id, part.item + ' × ' + part.quantity]));
    table(
      intro,
      guide.instructions.map((line) => ({
        Parts: line.items.map((id) => labels.get(id) || id).join(', '),
        Source: line.route,
        Instructions: line.detail,
      })),
    );
  }
  el(p, 'h3', 'Parts and materials');
  const files = (doc.view.files || []).filter((name) => name.endsWith('.step'));
  if (files.length) {
    const r = row(p);
    const item = chooser(
      r,
      files.map((name) => [name, name]),
    );
    btn(r, 'Save STL…', () => rpc('mesh', { filename: item.value, run: doc.run }));
  }

  table(
    p,
    data.items.map(({ item, quantity, method, vendor }) => ({ item, quantity, method, vendor })),
  );
  if (data.materials) details(p, 'Materials', data.materials);
}
async function inspect(name, run = doc.run) {
  const result = await rpc('inspect', { run, name });
  if (name.toLowerCase().endsWith('.glb')) return showGeometry(result.base64, name);
  const p = modal(name);
  if (name.toLowerCase().endsWith('.pdf')) {
    const blob = new Blob([Uint8Array.from(atob(result.base64), (c) => c.charCodeAt(0))], {
      type: 'application/pdf',
    });
    const url = URL.createObjectURL(blob);
    el(p, 'iframe', null, 'pdf').src = url;
    $('modal').addEventListener('close', () => URL.revokeObjectURL(url), { once: true });
  } else if (result.text != null) {
    if (result.truncated) el(p, 'p', 'Showing the first 256 KiB.');
    el(p, 'pre', result.text);
  } else {
    const img = el(p, 'img');
    img.style.maxWidth = '100%';
    const mime = { svg: 'svg+xml', jpg: 'jpeg', png: 'png', jpeg: 'jpeg' }[
      name.split('.').pop().toLowerCase()
    ];
    img.src = 'data:image/' + mime + ';base64,' + result.base64;
  }
  btn(row(p), 'Save as…', () => rpc('export', { run, name }));
}
let presented = false,
  lastPresentation = Date.now() / 1000;
async function showGeometry(glb, name, highlights = []) {
  await show('Model');
  presented = true;
  await gpu.load({ view: { glb } });
  gpu.highlight(highlights);
  $('legend').textContent = 'Review · ' + name;
  $('options').replaceChildren();
  btn($('options'), 'Return to design', () => open('open'));
}
function field(p, title, value, type = 'text') {
  const label = el(p, 'label', title + ' ');
  const input = el(label, 'input');
  input.type = type;
  input.value = value;
  if (type === 'number') {
    input.step = 'any';
    input.style.width = '84px';
  }
  return input;
}
function filesFor(p, regex, view = doc.view) {
  for (const name of view?.files || []) {
    if (!regex.test(name)) continue;
    const r = row(p);
    btn(r, 'Save ' + name + '…', () => rpc('export', { run: view.run, name }));
    if (/\.(pdf|svg|png|jpg|glb|json|csv|txt|dxf)$/i.test(name))
      btn(r, 'View', () => inspect(name, view.run));
  }
}
function showPaths(node, result) {
  node.replaceChildren();
  const { width, depth } = result.area;
  const canvas = el(node, 'canvas');
  canvas.width = 720;
  canvas.height = 460;
  canvas.className = 'bed';
  const ctx = canvas.getContext('2d'),
    scale = Math.min(640 / width, 390 / depth);
  ctx.translate((720 - width * scale) / 2, (460 + depth * scale) / 2);
  ctx.scale(scale, -scale);
  ctx.lineWidth = 1 / scale;
  ctx.strokeStyle = '#688296';
  ctx.fillStyle = '#1e313e';
  ctx.fillRect(0, 0, width, depth);
  ctx.strokeRect(0, 0, width, depth);
  function poly(path, color) {
    ctx.beginPath();
    for (const [x, y] of path) ctx.lineTo(x, y);
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
    ctx.strokeStyle = '#d5fff7';
    ctx.stroke();
  }
  if (result.area.exclude?.length) poly(result.area.exclude, '#954b45');
  Object.values(result.paths).forEach((paths, i) =>
    paths.forEach((path) => poly(path, 'hsl(' + ((i * 61 + 168) % 360) + ' 48% 43%)')),
  );
  el(node, 'p', result.parts.length + ' pieces · ' + width + ' × ' + depth + ' mm · Unsliced');
}
async function platePanel(p, selectedCopies = []) {
  if (!doc.run && !doc.board) {
    el(p, 'p', 'Choose a saved design or STEP assembly.');
    return;
  }
  const machines = await rpc('equipment');
  const data = doc.board
    ? doc.assembly.items.map((i) => ({ item: i.name, occurrences: [i.id] }))
    : (await rpc('parts', { run: doc.run })).items;
  const r = row(p),
    profiles = machines.machines.filter((m) => m.process === 'print');
  if (machines.studio)
    profiles.unshift({ ...machines.studio, name: machines.studio.printer, id: 'studio' });
  const machine = chooser(r, [
    ['custom', 'Custom printer'],
    ...profiles.map((m) => [m.id, m.name]),
  ]);
  const name = field(r, 'Name', 'My printer'),
    width = field(r, 'Width mm', 256, 'number'),
    depth = field(r, 'Depth mm', 256, 'number');
  machine.value = profiles.some((m) => m.id === machines.selected) ? machines.selected : 'custom';
  const scene = el(p, 'div');
  function settings() {
    const item = profiles.find((m) => m.id === machine.value);
    if (item) {
      name.value = item.name;
      width.value = item.width;
      depth.value = item.depth;
    }
    for (const input of [name, width, depth]) input.disabled = machine.value === 'studio';
    scene.replaceChildren();
  }
  machine.onchange = settings;
  settings();
  const profile = () => ({
    id: machine.value,
    name: name.value,
    process: 'print',
    width: +width.value,
    depth: +depth.value,
  });
  btn(r, 'Save equipment', async () => {
    const value = profile();
    if (value.id === 'custom') value.id = 'printer-' + crypto.randomUUID().slice(0, 8);
    const all = machines.machines.filter((m) => m.id !== value.id);
    if (value.id !== 'studio') all.push(value);
    await rpc('equipment', { list: { machines: all, selected: value.id } });
    await show('Plate');
  });
  el(
    p,
    'p',
    'Select up to 32 individual pieces. Manual bed dimensions omit printer exclusion zones. Check fit, orientation and supports in your slicer.',
  );
  const choices = el(p, 'div', null, 'choices');
  for (const part of data)
    for (const id of part.occurrences || []) {
      const label = el(choices, 'label');
      const box = el(label, 'input');
      box.type = 'checkbox';
      box.value = id;
      box.checked = selectedCopies.includes(id);
      el(label, 'span', part.item + ' · ' + id);
    }
  const get = () => ({
    run: doc.run,
    step_revision: doc.assembly?.revision,
    items: [...choices.querySelectorAll('input:checked')].map((i) => i.value),
    machine: profile(),
  });
  const actions = row(p);
  btn(
    actions,
    'Arrange plate',
    async () => {
      const args = get();
      if (!args.items.length) throw Error('Choose a part first.');
      const result = await rpc('plate', args);
      showPaths(scene, result);
      const save = row(scene);
      btn(
        save,
        'Save 3MF…',
        async () => {
          if (json(args) !== json(get())) throw Error('Arrange the updated plate first.');
          const written = await rpc('exportPlate', args);
          if (written) status(written.receipt.warning);
        },
        'accent',
      );
      if (!doc.board && args.machine.id === 'studio') {
        btn(save, 'Prepare Bambu 3MF', async () => {
          if (json(args) !== json(get())) throw Error('Arrange the updated plate first.');
          const data = await rpc('guide', { run: doc.run });
          if (!data.printer_profile) throw Error('Save compatible presets in Bambu Studio first.');
          await projectTools().prepare(data, {
            plate: true,
            items: args.items,
            profile: data.printer_profile,
          });
        });
      }
      if (!doc.board && args.machine.id === 'studio')
        btn(
          save,
          'Estimate in Bambu Studio',
          async () => (details(scene, 'Slice estimate', await rpc('slice', args)).open = true),
        );
    },
    'accent',
  );
  btn(actions, 'Select all', () => {
    for (const box of choices.querySelectorAll('input')) box.checked = true;
    scene.replaceChildren();
  });
  choices.onchange = r.oninput = () => scene.replaceChildren();
}
async function drawingPanel(p, v) {
  const run = doc.drawings?.[doc.revision];
  if (run) v = await rpc('drawingResult', { run });
  if (doc.revision && !doc.board) {
    el(
      p,
      'p',
      'Generate a review drawing from the saved revision. Add a section to a part sheet for DXF export.',
    );
    const r = row(p);
    const part = chooser(r, [
      ['', 'Whole assembly'],
      ...Object.keys(v.source?.graph?.parts || {}).map((k) => [k, k]),
    ]);
    const axis = chooser(r, [
      ['', 'No section'],
      ['x', 'Section X'],
      ['y', 'Section Y'],
      ['z', 'Section Z'],
    ]);
    const at = field(r, 'Offset mm', 0, 'number');
    btn(
      r,
      'Generate drawing',
      async () => {
        const sheet = part.value ? { target: 'part', part: part.value } : { target: 'assembly' };
        if (axis.value) sheet.section = { axis: axis.value, at_mm: +at.value, dxf: !!part.value };
        await open('drawing', { revision: doc.revision, sheets: [sheet] });
        await show('Drawings');
      },
      'accent',
    );
  } else el(p, 'p', 'Apply a native design revision to create a new drawing.');
  filesFor(p, /\.(pdf|dxf|svg)$/i, v);
  if (v.drawing) {
    el(p, 'h3', 'Sheet review');
    for (const sheet of v.drawing.sheets || [])
      details(p, sheet.title || sheet.part || 'Assembly', sheet);
    details(p, 'Drawing report', v.drawing);
  }
}
function electricalPanel(p, v) {
  if (v.conductors) conductors(p, v.conductors);
  const messages = doc.messages.filter((m) => m.topic === 'electrical');
  for (const m of messages) {
    el(p, 'p', m.text);
    if (!m.diagram) continue;
    for (const block of m.diagram.blocks || []) {
      const r = row(p);
      el(r, 'b', block.label);
      el(r, 'small', [block.role, block.bus, block.address].filter(Boolean).join(' · '));
      if (block.occurrence)
        btn(r, 'Locate in model', async () => {
          await show('Model');
          gpu.highlight([block.occurrence]);
        });
    }
    table(
      p,
      (m.diagram.links || []).map((l) => ({
        from: [l.source, l.source_port].filter(Boolean).join(' · '),
        signal: l.signal,
        to: [l.target, l.target_port].filter(Boolean).join(' · '),
        branch: l.branch,
      })),
    );
  }
  if (!messages.length)
    el(
      p,
      'p',
      'Use Electrical chat to plan devices, buses, ports and wiring for the displayed model.',
    );
  const line = row(p);
  btn(line, 'Electrical chat', () => {
    $('topic').value = 'electrical';
    messagesForTopic();
    $('prompt').focus();
  });
  if (doc.revision && !doc.board)
    btn(line, 'Check saved cable routes', async () => {
      await open('harness', { revision: doc.revision });
      await show('Electrical');
    });
  if (v.wiring) {
    details(p, 'Routing checks', v.wiring.summary).open = true;
    details(p, 'Circuit data', v.wiring);
  }
  filesFor(p, /wire|wiring|schematic|harness|circuit|netlist/i);
}
function messagesForTopic() {
  messages();
}
let playing = 0;
function playback() {
  cancelAnimationFrame(playing);
  $('playback')?.remove();
  const frames = doc.view?.motion?.frames;
  if (!frames?.length || page !== 'Model' || presented) return;
  const bar = row($('scene'));
  bar.id = 'playback';
  const toggle = btn(bar, 'Play', () => {
    if (playing) {
      stop();
      return;
    }
    if (+slider.value === frames.length - 1) slider.value = 0;
    const start = performance.now() - frames[+slider.value].at_s * 1000;
    toggle.textContent = 'Pause';
    function step(t) {
      while (
        +slider.value < frames.length - 1 &&
        frames[+slider.value + 1].at_s <= (t - start) / 1000
      )
        slider.value = +slider.value + 1;
      render();
      if (+slider.value < frames.length - 1) playing = requestAnimationFrame(step);
      else stop();
    }
    playing = requestAnimationFrame(step);
  });
  function stop() {
    cancelAnimationFrame(playing);
    playing = 0;
    toggle.textContent = 'Play';
  }
  stop();
  const slider = el(bar, 'input');
  slider.type = 'range';
  slider.min = 0;
  slider.max = frames.length - 1;
  slider.value = 0;
  const time = el(bar, 'span');
  function render() {
    const frame = frames[+slider.value];
    time.textContent = frame.at_s.toFixed(3) + ' s';
    gpu.pose(frame);
  }
  slider.oninput = () => {
    stop();
    render();
  };
  const witness = doc.view.clearance?.witness || doc.view.clearance?.tightest_sample;
  if (witness)
    btn(bar, 'Closest approach', () => {
      stop();
      slider.value = Math.max(
        0,
        frames.findIndex((f) => f.at_s === witness.at_s),
      );
      render();
      gpu.highlight(witness.occurrences);
    });
  render();
}
function motionPanel(p, v) {
  if (v.motion) {
    btn(row(p), 'Play in 3D', () => show('Model'), 'accent');
    details(p, 'Clearance review', v.clearance).open = true;
  }
  el(
    p,
    'p',
    'Sweep a joint on the saved native revision. Use degrees for angle, millimetres for linear movement and seconds for duration.',
  );
  if (!doc.revision) return;
  const r = row(p);
  const mate = field(r, 'Mate ID', Object.keys(v.source?.graph?.mates || {})[0] || '');
  const axis = chooser(
    r,
    ['angle', 'axial', 'x', 'y'].map((k) => [k, k]),
  );
  const start = field(r, 'Start', 0, 'number'),
    end = field(r, 'End', 90, 'number'),
    duration = field(r, 'Time', 2, 'number'),
    gap = field(r, 'Clearance mm', 0.25, 'number');
  btn(
    row(p),
    'Run clearance study',
    async () => {
      await open('motion', {
        revision: doc.revision,
        tracks: [{ mate: mate.value, axis: axis.value, values: [+start.value, +end.value] }],
        times: [0, +duration.value],
        gap: +gap.value,
      });
    },
    'accent',
  );
}
function viewPanel() {
  const p = modal('View controls');
  const r = row(p),
    camera = chooser(r, [
      ['perspective', 'Perspective'],
      ['parallel', 'Parallel'],
    ]);
  const colors = chooser(
    r,
    ['Original colors', 'Muted contrast', 'Color by occurrence'].map((s) => [s, s]),
  );
  const section = chooser(r, [
    ['', 'No section'],
    ['x', 'Cut X'],
    ['y', 'Cut Y'],
    ['z', 'Cut Z'],
  ]);
  const offset = field(r, 'Offset mm', 0, 'number'),
    keep = chooser(r, [
      ['lower', 'Keep lower'],
      ['upper', 'Keep upper'],
    ]);
  btn(
    row(p),
    'Apply',
    () => {
      gpu.style({
        projection: camera.value,
        part_colors: colors.value,
        section: section.value
          ? { axis: section.value, at_mm: +offset.value, keep: keep.value }
          : 'off',
      });
      $('modal').close();
    },
    'accent',
  );
}
async function command(item) {
  let error;
  try {
    if (item.action === 'open') await showGeometry(item.models[0], item.target.viewer_file);
    if (item.action === 'compare') {
      await showGeometry(item.models[0], 'Baseline');
      const p = $('options');
      for (const [i, title] of ['Baseline', 'Candidate'].entries())
        btn(p, title, async () => {
          await gpu.load({ view: { glb: item.models[i] } }, true);
          $('legend').textContent = title;
        });
      btn(
        p,
        'Changes',
        () => (details(modal('Compare'), 'Differences', item.report.difference).open = true),
      );
    }
    if (item.action === 'highlight')
      gpu.highlight(
        item.mode === 'clear' ? [] : item.occurrences,
        item.mode === 'isolate' ? item.occurrences : null,
      );
    if (item.action === 'style') {
      gpu.style(item.style);
      if (item.style.canvas === 'drawing') await show('Drawings');
    }
  } catch (e) {
    error = e.message;
  }
  await rpc('ack', { id: item.id, ok: !error, message: error });
  if (error) throw Error(error);
}

async function syncSaved() {
  if (request || locked() || ($('modal').open && $('caption').textContent !== 'Projects')) return;
  const busy = [...turns.keys()].map((id) => id.split('/')[0]);
  if (doc && ($('prompt').value || strokes.length)) busy.push(doc.project);
  const changes = await rpc('syncSaved', { busy });
  if (
    $('modal').open &&
    $('caption').textContent === 'Projects' &&
    changes.some((item) => item.state === 'received')
  )
    await home();
  else if (
    !turns.has(projectID()) &&
    !$('prompt').value &&
    !strokes.length &&
    changes.some(
      (item) =>
        item.state === 'received' && item.project === doc?.project && item.branch === doc.branch,
    )
  ) {
    const previous = page;
    await open('open', { project: doc.project, branch: doc.branch });
    if (previous !== 'Model') await show(previous);
  }
  if (changes.length)
    status(changes.map((item) => item.project + ' · ' + (item.message || item.state)).join('   '));
}
async function handoff() {
  if (
    turns.has(projectID()) ||
    request ||
    locked() ||
    !doc ||
    document.hidden ||
    $('modal').open ||
    page !== 'Model' ||
    doc.board
  )
    return;
  const item = await rpc('commands');
  if (item) return command(item);
  const update = await rpc('handoff', { since: lastPresentation });
  if (!update) return;
  lastPresentation = update.updated;
  await showGeometry(update.glb, update.viewer_file, update.highlights);
}

async function show(name, data) {
  if (!doc) return home();
  if (presented) {
    presented = false;
    await gpu.load(doc);
  }
  page = name;
  const p = $('panel'),
    v = doc.view || {};
  for (const b of $('tabs').children) b.classList.toggle('active', b.textContent === name);
  p.replaceChildren();
  p.hidden = name === 'Model';
  $('scene').hidden = !p.hidden;
  p.scrollTop = 0;
  playback();
  if (name === 'Model') return model();
  if (name === 'History' || name === 'Tools') {
    const line = row(p);
    btn(line, 'Work in parallel…', () => parallelReview());
    if (!doc.board && doc.run) btn(line, 'Subsystems and copies…', subsystemPanel);
    if (doc.revision && !doc.board && (doc.branch || 'main') === 'main')
      btn(line, 'Check subsystems together…', teamPanel);
  }
  if (name === 'Edit') return edit(p, v);
  if (name === 'Tools') return toolbox(el(p, 'div'), data);
  if (name === 'Simulate') return study(p, data);
  if (name !== 'Make' || doc.board || !doc.run) el(p, 'h2', name);
  if (name === 'Drawings') return drawingPanel(p, v);
  if (name === 'Motion') return motionPanel(p, v);
  if (name === 'Electrical') return electricalPanel(p, v);
  if (name === 'Options') return projectTools().options(p);
  if (name === 'Purchasing') return projectTools().purchasing(p, data);
  if (['Make', 'Plate', 'Manufacturing', 'Files'].includes(name)) {
    const links = row(p);
    btn(links, 'Printer apps & workshop', printerPanel);
    for (const item of doc.fabrication || [])
      if (item.run === doc.run && item.process === 'preform')
        btn(links, 'Review ' + item.label, () => formReview(item));
  }
  if (name === 'Manufacturing') return projectTools().manufacturing(p, data);
  if (name === 'Plate') return platePanel(p, data);
  if (name === 'Make') return makePanel(p);
  if (name === 'Brief') {
    const text = el(p, 'textarea');
    text.rows = 12;
    text.value = doc.brief || '';
    const r = row(p);
    btn(r, 'Save brief', () => open('brief', { text: text.value, version: doc.version }), 'accent');
    btn(r, 'Share project…', sharePanel);
    btn(r, 'Read-only handoff…', handoffPanel);
    btn(r, 'Attach reference…', () => open('attach'));
    details(p, 'References', doc.references).open = true;
    el(p, 'h3', 'Read-only project folders');
    el(
      p,
      'p',
      'Allow project tools and your selected AI client to read supported files in a local folder. Disconnecting stops future reads.',
    );
    const sources = el(p, 'div');
    function list(items) {
      sources.replaceChildren();
      for (const item of items.sources) {
        const line = row(sources);
        el(line, 'span', item.label);
        btn(line, 'Disconnect', async () =>
          list(await rpc('disconnectFolder', { source: item.source })),
        );
      }
    }
    btn(row(p), 'Choose a folder…', async () => {
      const result = await rpc('connectFolder');
      if (result) list(result);
    });
    list(await rpc('sources'));
  }
  if (name === 'Checks') {
    const entries = v.brief_checks?.checks || [];
    if (entries.length) {
      el(p, 'h3', 'Design requirements');
      table(
        p,
        entries.map(({ label, status, detail }) => ({ requirement: label, status, detail })),
      );
    }
    for (const m of doc.messages.filter((m) => m.topic === 'checks' && !m.work)) el(p, 'p', m.text);

    const { glb, source, bom, files, properties, ...summary } = v;
    details(p, 'Validation and warnings', doc.board ? doc.assembly.job : summary).open =
      !entries.length;
    if (properties) details(p, 'Physical properties', properties);
    btn(row(p), 'Browse analysis tools', () => show('Tools', 'check'));
  }
  if (name === 'Parts') {
    const r = row(p),
      info = el(p, 'div');
    btn(r, 'Bill of materials', () => show('Parts'));
    btn(r, 'Inventory', () => inventory(info));
    if (!doc.board && doc.run) btn(r, 'Buy or make', () => show('Purchasing'));
    btn(r, 'Build guide', () => show('Make'));
    btn(r, 'Electrical', () => show('Tools', 'electrical'));
    if (doc.board)
      table(
        info,
        doc.assembly.items.map(({ id, name, box }) => ({ id, name, box })),
      );
    else if (v.bom?.length && v.bom.every((item) => item.occurrence && item.part)) {
      const draw = guideDrawings(gpu.guideParts());
      const list = el(info, 'table');
      const titles = el(list, 'tr');
      for (const name of ['Part', 'Component', 'Copy', '']) el(titles, 'th', name);
      const observer = new IntersectionObserver((entries) => {
        for (const { target, isIntersecting } of entries) {
          if (!isIntersecting || !target.isConnected) continue;
          observer.unobserve(target);
          try {
            if (!draw(target, { visible: [target.dataset.copy], added: [] }, 144, 96))
              target.remove();
          } catch {
            target.remove();
          }
        }
      });
      for (const item of v.bom) {
        const tr = el(list, 'tr');
        const cell = el(tr, 'td');
        const key = item.occurrence;
        const canvas = el(cell, 'canvas', null, 'componentThumb');
        canvas.setAttribute('aria-label', item.part);
        canvas.dataset.copy = key;
        observer.observe(canvas);
        el(tr, 'td', item.part.replaceAll('_', ' '));
        el(tr, 'td', key.replaceAll('_', ' '));
        btn(el(tr, 'td'), 'Locate', async () => {
          await show('Model');
          focusParts([key]);
        });
      }
      const raw = el(info, 'details');
      el(raw, 'summary', 'Dimensions and placement data');
      table(raw, v.bom);
    } else table(info, v.bom);
  }
  if (name === 'Files') {
    projectTools().receipts(p);
    el(
      p,
      'p',
      'Save an artifact from the displayed result. Save a copy uses the applied project revision.',
    );
    for (const file of v.files || []) {
      const r = row(p);
      btn(r, file + ' · Save as…', () => rpc('export', { run: doc.run, name: file }), 'card');
      if (/\.(pdf|png|jpe?g|svg|glb|csv|json|md|log|txt|gcode|dxf)$/i.test(file))
        btn(r, 'View', () => inspect(file));
    }
    if (!v.files?.length) btn(p, 'Browse export tools', () => show('Tools', 'export'));
  }
  if (name === 'History') {
    if (doc.board) {
      details(p, 'Placement history', doc.assembly.history).open = true;
      return;
    }
    if (doc.revision) await branchPanel(p);
    if (doc.branch === 'main') await versions(p);
    else el(p, 'h3', 'Revision history');
    for (const h of doc.history || []) {
      card(p, h.title || h.kind, h.revision, () => open('revision', { revision: h.revision }));
      if (h.revision !== doc.revision)
        btn(p, 'Preview restore', () =>
          open('restore', { revision: h.revision, label: 'Restore ' + h.revision.slice(0, 8) }),
        );
    }
    el(p, 'h3', 'Design results');
    for (const id of [...(doc.runs || [])].reverse())
      card(p, id, id === doc.run ? 'On screen' : 'Inspect', () => open('view', { run: id }));
  }
}
function bind() {
  for (const t of 'Model Brief Options Edit Parts Make Purchasing Manufacturing Plate Simulate Checks Drawings Motion Electrical Files History Tools'.split(
    ' ',
  ))
    btn($('tabs'), t, () => show(t));
  for (const [k, dir] of [
    ['Fit'],
    ['Top', [0, 1, 0.00001]],
    ['Front', [0, 0, 1]],
    ['Right', [1, 0, 0]],
  ])
    btn($('camera'), k, () => gpu.fit(dir));
  btn($('camera'), 'View…', viewPanel);
  btn($('camera'), 'Wire', () => gpu.wire());
  btn($('camera'), 'Hide / show', () => gpu.hide());
  const explode = el($('camera'), 'input');
  explode.type = 'range';
  explode.min = 0;
  explode.max = 2;
  explode.step = 0.01;
  explode.value = 0;
  explode.title = 'Explode assembly';
  explode.style.width = '78px';
  explode.oninput = () => gpu.explode(+explode.value);
  for (const k of 'design environment options simulate checks purchasing assembly electrical parts make history'.split(
    ' ',
  ))
    $('topic').add(new Option(k, k));
  for (const k of 'auto fast balanced best client economy includedMax'.split(' '))
    $('quality').add(new Option(k, k));
  $('modal').addEventListener('close', () => {
    $('content').querySelector('iframe')?.remove();
    if (!request && !$('modal').open && updates.has(projectID()) && !turns.has(projectID()))
      run(() => open('open', { project: doc.project, branch: doc.branch }))();
  });
  let lastTopic = 'design';
  $('topic').onfocus = () => {
    lastTopic = $('topic').value;
  };
  $('topic').onchange = () => {
    if (!doc) return;
    const prior = doc.codexDrafts?.[lastTopic];
    if (prior && $('prompt').value === prior.text) {
      $('prompt').value = '';
      $('prompt').rows = 3;
      strokes = [];
      $('draw').textContent = 'Sketch';
    }
    if (savedRequest() && $('prompt').value && $('prompt').value !== savedRequest().text) {
      $('topic').value = lastTopic;
      status('Finish your current draft before opening another saved request.');
      return;
    }
    lastTopic = $('topic').value;
    pinned = false;
    restoreRequest();
    messages();
  };
  const r = row($('compose')),
    label = el(r, 'label', 'Agent mode '),
    a = el(label, 'input');
  a.type = 'checkbox';
  a.id = 'agent';
  $('provider').onchange = run(async () => {
    const value = $('provider').value;
    if (value !== 'demo' && value !== connection.provider)
      await connect(value, value === 'codex' ? 'account' : null);
  });
  $('client').onchange = run(() => connect($('client').value));
  for (const [id, fn] of Object.entries({
    home,
    open: () => open('openFile'),
    new: () => nameDialog(),
    title: () => (doc ? nameDialog(true) : home()),
    save: () => rpc('save'),
    folder: () => rpc('showFolder'),
    send,
    feedback: feedbackPanel,
    draw: sketch,
    attach: () => open('attach'),
    stop: cancel,
    stopChat: cancel,
    account: accountPanel,
    dismiss: () => $('modal').close(),
  }))
    $(id).onclick = run(fn);
  $('prompt').onkeydown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      $('send').click();
    }
  };
  document.onkeydown = (e) => {
    if (
      e.key === 'Escape' &&
      ((request && !background.has(request.action)) || (turns.has(projectID()) && !$('modal').open))
    ) {
      e.preventDefault();
      cancel();
      return;
    }
    if (locked()) return;
    if (e.ctrlKey && !$('modal').open) {
      const id = { s: 'save', o: 'open', n: 'new' }[e.key];
      if (id) {
        e.preventDefault();
        $(id).click();
      }
    }
  };
}
async function checkPictures(g, checks, click) {
  const panel = $('panel');
  function hasInk(canvas) {
    if (!canvas || !canvas.getBoundingClientRect().width) return false;
    const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
    let ink = 0;
    for (let j = 0; j < pixels.length; j += 16) if (pixels[j] < 220 && pixels[j + 3]) ink++;
    return ink > 10;
  }
  const tabs = [...panel.querySelectorAll('.stepRail button')];
  if (tabs.length !== g.guide.steps.length) throw Error('Incomplete step rail');
  checks.pictures = 0;
  checks.placements = 0;
  for (const [i, step] of g.guide.steps.entries()) {
    if (i) await click('panel', 'Next');
    const area = panel.querySelector('.stepPage'),
      image = area.querySelector('.stepDrawing');
    const spec = g.illustrations[i];
    if (
      page !== 'Make' ||
      !area.textContent.includes(step.action) ||
      !area.textContent.includes(step.check) ||
      !tabs[i].hasAttribute('aria-current')
    )
      throw Error('Missing step ' + (i + 1));
    if (!spec.visible.length) continue;
    if (
      !hasInk(image) ||
      image.dataset.parts !== JSON.stringify(spec.visible) ||
      !hasInk(area.querySelector('.partDrawing'))
    )
      throw Error('Missing illustration ' + (i + 1));
    checks.pictures++;
    const side = image.dataset.side;
    if (+image.dataset.callouts !== (step.callouts?.length || 0))
      throw Error('Missing feature arrows');
    if ((step.underside_up ?? spec.insert_from === '-Z') !== (side === 'underside'))
      throw Error('Incorrect approach view');
    if (!i) {
      await click('panel', side === 'top' ? 'Show underside' : 'Show upright');
      if (area.querySelector('.stepDrawing').dataset.side === side)
        throw Error('Orientation unchanged');
      await click('panel', side === 'top' ? 'Show upright' : 'Show underside');
    }
    if (+image.dataset.arrows) {
      await click('panel', 'Show fitted');
      const fitted = area.querySelector('.stepDrawing');
      if (!hasInk(fitted) || +fitted.dataset.arrows) throw Error('Missing fitted view');
      await click('panel', 'Show placement');
      if (!+area.querySelector('.stepDrawing').dataset.arrows) throw Error('Missing arrow');
      checks.placements++;
    }
  }
  if (tabs.length > 1) await click('panel', 'Previous');
  await tabs[0].onclick();
  await click('panel', 'Preparation & limits');
  await click('panel', 'Back to steps');
  for (let i = 0; i < 50 && !tabs[0].querySelector('canvas'); i++) await wait(50);
  if (
    !checks.pictures ||
    !tabs[0].hasAttribute('aria-current') ||
    !hasInk(tabs[0].querySelector('canvas'))
  )
    throw Error('Missing thumbnail');
}
async function checkGuide(checks) {
  const click = async (where, label) => {
    let button = [...$(where).querySelectorAll('button')].find((b) => b.textContent === label);
    if (!button || button.disabled) throw Error('Missing ' + label);
    await button.onclick();
  };
  const runId = doc.run,
    rev = doc.revision,
    topic = $('topic').value;
  checks.tabs = [];
  for (const b of [...$('tabs').children]) {
    await b.onclick();
    if (page !== b.textContent || $('modal').open)
      throw Error('Tab failed ' + b.textContent + ' ' + $('content').textContent.slice(0, 140));
    checks.tabs.push(page);
  }
  await show('Make');
  $('agent').checked = false;
  $('quality').value = 'balanced';
  $('prompt').value = 'Unsent draft';
  await click('panel', 'Generate guide with AI');
  checks.draft =
    $('prompt').value === 'Unsent draft' && !$('agent').checked && topic === $('topic').value;
  checks.sameDesign = doc.run === runId && doc.revision === rev;
  if (doc.sendError || $('modal').open || page !== 'Make' || !checks.draft || !checks.sameDesign)
    throw Error(
      doc.sendError || $('content').textContent.slice(0, 200) || 'Draft or design changed',
    );
  const g = await rpc('guide', { run: runId });
  if (!g.guide || g.partial || g.stale) throw Error('Guide not complete');
  checks.steps = g.guide.steps.length;
  checks.parts = g.items.length;
  await checkPictures(g, checks, click);
  await open('open', { project: doc.project });
  await show('Make');
  const again = await rpc('guide', { run: doc.run });
  checks.reopened =
    JSON.stringify(g.guide) === JSON.stringify(again.guide) &&
    $('panel').querySelector('.stepDrawing')?.dataset.parts ===
      JSON.stringify(g.illustrations[0].visible) &&
    $('panel').textContent.includes('Regenerate with AI');
  if (!checks.reopened) throw Error('Did not persist');
  if (!$('panel').querySelector('table')?.textContent.includes('× 2'))
    throw Error('Missing part quantity');
}
async function checkProjectBrowser(checks, design, step) {
  const group = (id) =>
    [...$('content').querySelectorAll('.projectGroup')].find((n) => n.dataset.project === id);
  const image = async (id) => {
    const line = group(id);
    if (!line) throw Error('Missing saved project');
    line.scrollIntoView({ block: 'center' });
    for (let n = 0; n < 240 && !line.querySelector('canvas'); n++) await wait(100);
    const canvas = line.querySelector('canvas');
    if (!canvas) throw Error('Missing project thumbnail for ' + line.innerText);
    const pixels = canvas.getContext('2d').getImageData(0, 0, 144, 120).data;
    if (!pixels.some((v, i) => i % 4 === 0 && v < 230)) throw Error('Blank project thumbnail');
    return canvas;
  };
  await home();
  const first = await image(step);
  const second = await image(design);
  const line = group(design);
  const toggle = line.querySelector('.projectToggle');
  if (toggle.getAttribute('aria-expanded') !== 'false') throw Error('Chats expanded on load');
  await toggle.onclick();
  const chat = line.querySelector('[data-topic="design"]');
  if (!chat.getClientRects().length || doc.project !== step)
    throw Error('Opening chats switched project');
  await chat.onclick();
  if (doc.project !== design || $('topic').value !== 'design' || !doc.messages.length)
    throw Error('Chat navigation failed');
  await home();
  if ((await image(step)) !== first || (await image(design)) !== second)
    throw Error('Uncached picture');
  await group(design).querySelector('.projectToggle').onclick();
  if (!group(design).querySelector('.projectThreads').hidden) throw Error('Cannot collapse chats');
  await group(step).querySelector('.projectTitle').onclick();
  if (doc.project !== step || !doc.board) throw Error('STEP project navigation failed');
  checks.projectBrowser = { cad: true, step: true, cached: true, expand: true, chat: true };
}

async function checkConcurrentProjects(checks) {
  $('provider').value = 'demo';
  const design = 'Design an 80 x 45 x 8 mm plate with a 6 mm hole';
  const startProject = async (title) => {
    await open('new', { title });
    $('prompt').value = design;
    const job = send().catch((e) => {
      if (!e.detached) throw e;
    });
    return { key: projectID(), project: doc.project, job };
  };
  const first = await startProject('First independent plate');
  const second = await startProject('Second independent plate');
  if (turns.size !== 2) throw Error('Expected two project workers');
  await home();
  const group = (item) =>
    [...$('content').querySelectorAll('.projectGroup')].find(
      (n) => n.dataset.project === item.project,
    );
  if (group(first).querySelector('.jobStatus').textContent !== 'Working…')
    throw Error('No project status');
  await group(first).querySelector('.jobStop').onclick();
  await first.job;
  if (updates.get(first.key)?.state !== 'Stopped' || !turns.has(second.key))
    throw Error('Wrong job stopped');
  await open('new', { title: 'Third independent project' });
  $('prompt').value = 'Unsent third project note';
  const third = doc.project;
  await second.job;
  if (
    updates.get(second.key)?.state !== 'Reply ready' ||
    doc.project !== third ||
    $('prompt').value !== 'Unsent third project note'
  )
    throw Error(
      'Background result changed another project: ' + (updates.get(second.key)?.error || ''),
    );
  await home();
  await group(second).querySelector('.projectTitle').onclick();
  if (doc.project !== second.project || doc.options.length !== 2 || updates.has(second.key))
    throw Error('Missing background CAD');
  await open('open', { project: third });
  if ($('prompt').value !== 'Unsent third project note') throw Error('Draft lost');
  checks.concurrentProjects = { navigation: true, stopOne: true, cad: true, draft: true };
  $('prompt').value = '';
  $('provider').value = 'codex';
}

async function checkParity(checks) {
  const first = gpu.ids()[0];
  if (!first || !focusParts([first]) || !gpu.pixels())
    throw Error('Failed to focus a real occurrence.');
  gpu.focus([first], true);
  gpu.highlight([]);
  gpu.fit();
  stageBar();
  checks.partFocus = true;
  const parent = doc.project,
    run = doc.run;
  await subsystemPanel();
  if (!$('content').textContent.includes('Create subsystem')) throw Error('Subsystem form missing');
  $('modal').close();
  await open('subsystem', {
    operation: 'subsystem',
    run,
    title: 'Test subsystem',
    goal: 'Check mounting clearance',
  });
  if (doc.project === parent || run === doc.run) throw Error('Subsystem reused parent');
  await open('subsystem', { operation: 'submit', run: doc.run, goal: 'Check mounting clearance' });
  await open('open', { project: parent });
  const submissions = await rpc('subsystem', { operation: 'list', run });
  if (doc.run !== run || submissions.choices.length !== 1) throw Error('Missing subsystem');
  checks.subsystem = true;
  await open('preview', { source: starter });
  await compareStages(run);
  if (!$('stages').textContent.includes('Before')) throw Error('Comparison unavailable');
  await show('Model');
  checks.stageHistory = true;
  const sample = {
    loads: [first],
    floor: gpu.ids()[1],
    retained: 1,
    frames: [
      [0, 0, 0, 0, 10],
      [1, 20, 2, 10, 10],
    ],
    first_exit_s: {},
  };
  if (
    !validReplay(sample) ||
    validReplay({
      ...sample,
      frames: [
        [0, 0],
        [0, 0],
      ],
    })
  )
    throw Error('Invalid motion samples.');
  gpu.replay(sample, 0.5);
  gpu.trace(
    [
      [0, 0, 10],
      [2, 10, 10],
    ],
    1,
  );
  await gpu.load(doc);
  checks.replayAndWire = true;
  await printerPanel();
  checks.printers =
    $('content').textContent.includes('Formlabs') &&
    $('content').textContent.includes('Bambu Studio');
  $('modal').close();
  const spec = await rpc('profilePreview', {
    data: JSON.stringify({
      version: 1,
      machines: [{ name: 'Classroom printer', process: 'print', width: 240, depth: 220 }],
    }),
  });
  if (!checks.printers || spec.machines[0].width !== 240)
    throw Error('Printer setup or workshop unavailable.');
  checks.workshop = true;
  parallelReview([
    { name: 'Frame', purpose: 'Strength' },
    { name: 'Lift', purpose: 'Travel' },
  ]);
  checks.parallel = $('content').querySelectorAll('input').length >= 5;
  $('modal').close();
  if (!checks.parallel) throw Error('Missing parallel review.');
}
async function smoke() {
  const checks = {};
  try {
    if (!locked()) throw Error('Workspace visible before connection');
    await updatePanel();
    checks.beforeLogin = $('modal').getBoundingClientRect().height > 0 && locked();
    if (!checks.beforeLogin) throw Error('Updates hidden before sign-in');
    $('modal').close();
    await start();
    if (locked() && $('client').value === 'codex' && !hasProjectKey) {
      const plans = $('connectActions').querySelectorAll('details.billingChoice');
      if (plans.length !== 2 || plans[0].open || plans[1].open)
        throw Error('Missing first-run choice');
      const input = plans[1].querySelector('input');
      plans[1].querySelector('summary').click();
      await wait(100);
      if (input.type !== 'password' || document.activeElement !== input)
        throw Error('Key entry not ready');
      input.value = 'test-only';
      input.dispatchEvent(new Event('input'));
      if (plans[1].querySelector('.accent').disabled) throw Error('Activation disabled');
      plans[0].querySelector('summary').click();
      await wait(100);
      if (plans[1].open || input.value || !plans[1].querySelector('.accent').disabled)
        throw Error('Key retained');
      checks.billingChoice = true;
      await plans[0].querySelector('.accent').onclick();
    }
    checks.connected = connection?.provider;
    if (locked()) throw Error($('notice').textContent);
    checks.clients = library.clients;
    await updatePanel();
    checks.updates = $('content').textContent.includes('automatically');
    await agentSetup('codex');
    checks.setup = $('content').querySelector('textarea').value.includes('Outpace-MCP.cmd');
    if (!checks.updates || !checks.setup) throw Error('Missing update or agent settings');
    await sharePanel();
    checks.sharing = $('content').textContent.includes('Connect GitHub');
    if (!checks.sharing) throw Error('Sharing panel unavailable');
    $('modal').close();
    if (!window.OUTPACE_GUIDE_TEST) await checkConcurrentProjects(checks);
    await open('new', { title: 'Assembly QA' });
    await show('Edit');
    await open('preview', { source: starter });
    if (window.OUTPACE_GUIDE_TEST) {
      await checkGuide(checks);
      bridge.postMessage({ action: 'finish', ok: true, checks });
      return;
    }
    checks.blocks = gpu.count();
    await checkParity(checks);
    if (checks.blocks !== 2) throw Error('Missing blocks');
    await open('apply', { id: doc.run });
    if (stageList().length >= 2) {
      const other = stageList().find((item) => item.id !== doc.run);
      await compareStages(other.id);
      if (!$('stages').textContent.includes('Before')) throw Error('Comparison unavailable.');
      await show('Model');
      checks.stageHistory = true;
    }
    await rpc('save');
    checks.saved = true;
    await rpc('export', { run: doc.run, name: 'assembly.step' });
    checks.step = true;
    await publishSelection();
    const context = await rpc('tool', { name: 'desktop_context', args: {} });
    if (context.project !== doc.project || !context.viewer_open)
      throw Error('Missing external context');
    checks.context = true;
    await show('Brief');
    checks.connections = $('panel').textContent.includes('Choose a folder');
    await show('Parts');
    checks.bom = $('panel').querySelectorAll('tr').length;
    for (let n = 0; n < 60 && !document.querySelector('.componentThumb[data-parts]'); n++)
      await wait(50);
    checks.partsPictures = document.querySelectorAll('.componentThumb[data-parts]').length;
    if (!checks.partsPictures) throw Error('Missing parts pictures');
    await show('Purchasing');
    const volume = $('panel').querySelector('select option[value="100"]')?.parentElement;
    if (!volume) throw Error('Missing quantity comparison');
    volume.value = '100';
    volume.onchange();
    checks.purchasing =
      $('panel').textContent.includes('per build') ||
      $('panel').textContent.includes('No priced parts');
    if (!checks.purchasing) throw Error('Missing cost summary');
    async function pushControl(name) {
      const button = [...$('panel').querySelectorAll('button')].find((b) => b.textContent === name);
      if (!button || button.disabled) throw Error('Missing action ' + name);
      await button.onclick();
      if ($('modal').open) throw Error($('content').textContent);
    }
    const amount = $('panel').querySelector('input[type=number]');
    amount.value = '121.45';
    await pushControl('Use quote');
    if (!$('panel').textContent.includes('$121.45')) throw Error('Quote missing');
    await pushControl('Export selection…');
    await pushControl('Export all comparisons…');
    await pushControl('Reset this quantity');
    checks.quotes = !$('panel').textContent.includes('$121.45');
    if (!checks.quotes) throw Error('Quote persisted after reset');
    await pushControl('Add to plate');
    if (!$('panel').querySelector('input:checked')) throw Error('Missing selection on plate');
    checks.plateFromParts = true;
    await show('Manufacturing');
    const guide = await rpc('guide', { run: doc.run });
    const part = guide.items.find((i) => i.id.startsWith('part:')).id;
    checks.prepared = [];
    for (const process of [
      'bom',
      'print',
      'mill',
      'router',
      'laser',
      'waterjet',
      'lathe',
      'mold',
      'sheet',
      'supplier',
    ]) {
      const receipt = await rpc('manufacture', {
        run: doc.run,
        revision: guide.revision,
        choice: process === 'bom' ? { process } : { process, part },
      });
      for (const f of receipt.files) {
        const saved = await rpc('savePrepared', {
          run: doc.run,
          folder: receipt.folder,
          name: f.filename,
        });
        if (saved.bytes !== f.bytes) throw Error('Incorrect file size');
      }
      checks.prepared.push([process, receipt.files.length]);
    }
    await pushControl('Prepare files');
    if (page !== 'Files' || !$('panel').textContent.includes('.3mf'))
      throw Error('Receipt not shown');
    await open('open', { project: doc.project });
    await show('Files');
    checks.reopenedFiles = $('panel').textContent.includes('.3mf');
    if (!checks.reopenedFiles) throw Error('Receipt not persisted');
    await show('Drawings');
    await open('drawing', { revision: doc.revision, sheets: [{ target: 'assembly' }] });
    await show('Drawings');
    checks.drawing = $('panel').textContent.includes('.pdf') && gpu.count() === 2;
    if (!checks.drawing) throw Error('Drawing failed');
    await show('History');
    const inventory = await rpc('inventory', { run: doc.run });
    checks.items = inventory.items.length;
    const first = inventory.items[0];
    const counted = await rpc('count', { run: doc.run, item: first.id, pieces: 2 });
    checks.inventory = counted.items[0].have === 2;
    await show('Make');
    checks.guide = !!(await rpc('guide', { run: doc.run })).items.length;
    checks.csv = (await rpc('partsCsv', { run: doc.run })).saved;
    await inspect('assembly.glb');
    checks.inspect = gpu.count() === 2;
    await open('open');
    const variant = await version('create', { name: 'Alternative' });
    const comparison = await version('compare', { source: variant.project });
    checks.versions = !!comparison.comparison;
    if (!checks.versions || !checks.inspect || !checks.csv || !checks.guide || !checks.inventory)
      throw Error('Workspace checks failed');
    if (!checks.connections || !checks.bom || !checks.items)
      throw Error('Project data unavailable');
    const mainRevision = doc.revision;
    await open('fork', { name: 'review', revision: mainRevision });
    await show('History');
    checks.branch =
      doc.branch === 'review' && doc.revision === mainRevision && doc.messages.length === 0;
    await open('open', { branch: 'main' });
    if (!checks.branch || doc.branch !== 'main' || doc.revision !== mainRevision)
      throw Error('Branch round trip failed');
    await show('Checks');
    await show('Files');
    checks.files = $('panel').querySelectorAll('.card').length;
    const illustrationFrame = illustration({ title: 'Control test', html: '<input type="range">' });
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error('Illustration did not load')), 15000);
      illustrationFrame.addEventListener(
        'load',
        () => {
          clearTimeout(timer);
          resolve();
        },
        { once: true },
      );
    });
    checks.isolated = illustrationFrame.isConnected && illustrationFrame.contentDocument === null;
    $('modal').close();
    if (!checks.isolated) throw Error('Illustration isolation failed');
    await show('Tools');
    checks.tools = tools.length;
    await show('Simulate');
    const template = $('panel').querySelector('.card');
    if (template) await template.onclick();
    checks.sliders = $('panel').querySelectorAll('input').length;
    await open('study', { case: { engine: 'interactive', template: 'gearbox' } });
    checks.study = !!doc.messages.at(-1).work;
    await open('new', { title: 'Plate QA' });
    $('provider').value = 'demo';
    $('prompt').value = 'Design an 80 x 45 x 8 mm plate with a 6 mm hole';
    strokes = [
      {
        tool: 'pen',
        color: 'blue',
        points: [
          [120, 120],
          [600, 120],
          [600, 340],
          [120, 340],
          [120, 120],
        ],
      },
    ];
    try {
      await send();
    } catch (e) {
      if (!e.message.includes('text only')) throw e;
    }
    if (!strokes.length) throw Error('Sketch lost');
    await extrude(80, 6);
    checks.extruded =
      doc.view.solids === 1 && doc.options[0].ready && doc.view.files.includes('image-check.json');
    checks.detached = strokes.length === 0;
    if (!checks.extruded || !checks.detached) throw Error('Sketch extrusion failed');
    await open('new', { title: 'Plate options QA' });
    $('prompt').value = 'Design an 80 x 45 x 8 mm plate with a 6 mm hole';
    await send();
    checks.options = doc.options.length;
    await show('Options');
    checks.comparison = $('panel').querySelectorAll('.optionDrawing[data-parts]').length;
    if (checks.comparison !== checks.options) throw Error('Missing CAD options');
    await open('apply', { id: doc.options[1].id });
    checks.applied = !!doc.revision;
    const designID = doc.project;
    await open('assembly', { run: doc.run });
    await checkProjectBrowser(checks, designID, doc.project);
    checks.stepMeshes = gpu.count();
    await show('Plate');
    const selection = {
      step_revision: doc.assembly.revision,
      items: [doc.assembly.items[0].id],
      machine: { name: 'QA', width: 256, depth: 256, process: 'print', id: 'qa' },
    };
    const plan = await rpc('plate', selection);
    checks.plate = plan.parts.length === 1 && Object.keys(plan.paths).length === 1;
    checks.threeMF = (await rpc('exportPlate', selection)).receipt.files[0].bytes;
    if (!checks.threeMF || !checks.plate) throw Error('3MF failed');
    await show('Model');
    checks.stl = (await rpc('mesh', { target: doc.assembly.items[0].id })).bytes;
    if (checks.stepMeshes !== 1) throw Error('Missing STEP geometry');
    $('provider').value = 'codex';
    await open('new', { example: 'cargo-robot' });
    checks.meshes = gpu.count();
    await wait(600);
    checks.viewport = [innerWidth, innerHeight];
    checks.overflow =
      document.body.scrollWidth > innerWidth || document.body.scrollHeight > innerHeight;
    if (checks.overflow) throw Error('Window overflow');
    checks.pixels = gpu.pixels();
    if (
      !checks.applied ||
      !checks.study ||
      !checks.sliders ||
      checks.tools < 100 ||
      checks.pixels < 1000
    )
      throw Error('Incomplete workspace');
    bridge.postMessage({ action: 'finish', ok: true, checks });
  } catch (e) {
    bridge.postMessage({ action: 'finish', ok: false, checks, reason: String(e), stack: e.stack });
  }
}
bind();
if (window.OUTPACE_TEST) smoke();
else {
  setInterval(() => syncSaved().catch((e) => status(e.message)), 5000);
  setInterval(() => handoff().catch((e) => status(e.message)), 3500);
  setInterval(() => publishSelection().catch((e) => status(e.message)), 10000);
  run(start)();
}
