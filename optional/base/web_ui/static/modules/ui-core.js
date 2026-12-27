
const UI_I18N = {
  en: {
    explorer: 'Explorer', chat: 'Chat', newChat: 'New', settings: 'Settings',
    save: 'Save', saved: 'Saved', cancel: 'Cancel', send: 'Send', stop: 'Stop',
    openFile: 'Open a file…', ready: 'Ready', done: 'Done', error: 'Error',
    stopping: 'Stopping…', stopped: 'Stopped',
    processing: 'Processing prompt…', thinking: 'Thinking…', generating: 'Generating…',
    choosingMode: 'Choosing mode',
    generatingChatTitle: 'Generating chat title',
    waitingForTool: 'Waiting for a tool',
    timedOut: 'Timed out',
    toolFailed: 'Failed',
    chatsFull: 'Chat limit reached. Delete a chat before creating a new one.',
    aggHint: 'Merge consecutive collapsible tool calls into one chat block',
    aggLabel: 'Merge tool calls when possible',
    autoApprove: 'Auto-approve risk up to',
    attach: 'Attach', attachSearch: 'Search project files…',
    createFile: 'New file', createDir: 'New folder', reveal: 'Show in explorer',
    download: 'Download',
    delete: 'Delete', rename: 'Rename', promptPh: 'Ask to edit a file, explain code, or plan the next change…',
    serverMode: 'Server mode',
    chatSettings: 'Chat settings', agentSettings: 'Agent settings',
    apiModel: 'API & model', systemPrompt: 'System prompt',
    tools: 'Tools', plugins: 'Plugins', resetSettings: 'Reset settings',
    streamResponses: 'Stream responses', showReasoning: 'Show reasoning',
    emptyStatus: 'Status on empty response', developerMode: 'Developer mode',
    sendMessage: 'Send message',
    sendEnter: 'Enter – send, Shift+Enter – new line',
    sendShift: 'Shift+Enter – send, Enter – new line',
    fileOpsOnly: 'File ops: names only', responseLang: 'Response language',
    baseUrl: 'Base URL', workspace: 'Workspace', undo: 'Undo', redo: 'Redo',
    close: 'Close', refresh: 'Refresh', provider: 'provider', model: 'model',
    notLoaded: 'not loaded', loaded: 'loaded', loading: 'loading…', offline: 'offline',
    available: 'available', ctx: 'ctx', compressAt: 'compress at XX%',
    tabAgent: 'Agent', tabApi: 'API & model', tabPrompt: 'System prompt',
    tabChat: 'Chat', tabTools: 'Tools', tabPlugins: 'Plugins', tabReset: 'Reset settings',
    tabMemory: 'Memory',
    memoryTitle: 'Memory',
    memoryFiles: 'Kerniq files and model files',
    memoryFilesHint: 'Only the standard folders ./workspace, ./attachments and ./downloads are counted. A custom path is not measured and has no limit.',
    memoryData: 'Kerniq data',
    notCounted: 'Custom path. Not counted.',
    serviceData: 'Service files',
    serviceHint: 'Settings and other Kerniq data. The limit does not delete them.',
    serviceUnknown: 'Service data size is not available on this database.',
    bindDb: 'Bind database',
    unbindDb: 'Unbind database',
    dbBound: 'Settings are in the database.',
    dbFiles: 'Settings are in files.',
    dbDegraded: 'The database is not answering. Files are in use.',
    dbCameBack: 'The database Kerniq was using stopped answering. Has it come back?',
    checkDb: 'Check and move',
    keepFiles: 'Keep files',
    dbEngine: 'Database',
    dbHost: 'Host',
    dbPort: 'Port',
    dbUser: 'User',
    dbPassword: 'Password',
    dbName: 'Database name',
    dbPasswordHint: 'The password is stored encrypted.',
    unbindConfirm: 'Copy settings back to files, check them, then remove the Kerniq tables?',
    workspace: 'Workspace', browse: 'Browse…', maxIterations: 'Max iterations',
    modelTimeout: 'Model response timeout', undoSize: 'Undo history size',
    provider: 'provider', model: 'model', temperature: 'Temperature',
    maxTokens: 'Max tokens', contextLength: 'Context length', apiToken: 'API token', refresh: 'Refresh',
    sortModels: 'Sort models', sortByName: 'Name', sortByParams: 'Parameters',
    sortByContext: 'Context length', sortAsc: 'Ascending', sortDesc: 'Descending',
    includeTools: 'Include tool catalog in context',
    factoryReset: 'Reset everything to factory defaults',
    requiresDouble: 'Requires double confirmation',
    toolsHeading: 'Tools',
    pluginsHeading: 'Plugins',
    stopUi: 'Stop UI',
    planTitle: 'Plan',
    planArchive: 'Archive',
    modePlan: 'Plan',
    modeAct: 'Act',
    autoAct: 'After Plan, run Act automatically',
    modeAuto: 'Auto Plan / Act',
    planCompleted: 'Completed',
    planFailed: 'Failed',
    planPartial: 'Partially completed',
    actDivider: 'Act',
    contextCompacted: 'Context compacted. Older turns were replaced by a memory note.',
    contextTrimmed: 'Context trimmed. Older turns were dropped. The latest turns were kept.',
    splitModels: 'Different model for Act',
    actModel: 'Act model',
    composePlan: 'Build a plan',
    showPlan: 'Show plan',
    parallelTools: 'Run tools in parallel',
    loopRetries: 'Loop retries',
    leaveVenv: 'Leave the virtual environment',
    useVenv: 'Use the virtual environment',
    useVenvShort: 'Stay in the sandbox',
    filterSites: 'Filter sites',
    filterSitesTip: 'When this is on, web addresses are checked before the model sees them. Block hides the list. Allow shows only the list.',
    siteListMode: 'Site list mode',
    blockTheList: 'Block the list',
    allowOnlyList: 'Allow only the list',
    domainsAndAddresses: 'Domains and addresses',
    domainsTip: 'One domain or IP per line. A domain includes its subdomains. An empty allow list blocks every web address.',
    venvOffTitle: 'Turn the virtual environment off?',
    dontNeedVenv: "I don't need that",
    venvOffBody: 'Shell commands will see programs installed on this computer. Wait 3 seconds. Host freedom stays hidden until you confirm, and it stays off.',
    approveAllTitle: 'Approve every action?',
    approveConfirm: 'Approve',
    approveAllBody: 'The agent will run tools, including dangerous ones, without asking. Wait 3 seconds. Cancel keeps the previous level.',
    hostFreedom: 'Host freedom',
    hostFreedomTitle: 'Host freedom',
    hostFreedomBody: 'The agent will see real paths and can run privileged commands, including network and system tools. It can read and change files outside ./workspace. Kerniq still blocks the obvious ways to wipe a disk. This is not a sandbox.',
    agent_chat_full: 'Full width chat',
    agent_chat_full_tip: 'On: messages use the whole window. The title, status, and input stay in a readable column. Off: the messages stay in that column too.',
    generateChatTitle: 'Generate a chat title',
    generateChatTitleTip: 'On: when a new chat is sent, the model names it first. If that fails, the title stays the first words of the message.',
    chatsLoadFailed: 'Chats did not load. Refresh the page before sending.',
    wantFreedom: 'I want freedom',
    wantSafe: 'I want safe',
    attachments: 'Attachments',
    downloads: 'Downloads',
    attachmentsFolder: 'Attachments folder',
    downloadsFolder: 'Downloads folder',
    attachmentsFolderTip: 'Where attached files are stored. A relative path starts at the Kerniq install folder, not inside the workspace.',
    downloadsFolderTip: 'Where downloaded files are stored. A relative path starts at the Kerniq install folder, not inside the workspace.',
    folderSpace: 'Folder space',
    folderSpaceHint: 'Each folder has its own limit for space Kerniq adds. Files that were already there are not counted. The default is 4 GB of new space.',
    clearFolder: 'Clear folder',
    clearConfirm: 'Clear',
    goBack: 'Go back',
    clearFolderBody: 'This deletes the files Kerniq can see in this folder. Git history and the virtual environment stay. Wait 3 seconds.',
    providerDesc: 'Description',
    packAuto: 'Auto-accept every tool in this pack',
    packMerge: 'Merge calls for every tool in this pack',
    fromProject: 'From the project',
    fromOutside: 'From outside',
    photo: 'Photo',
    photoHint: 'The current model can look at it',
    modelNoVision: 'This model cannot view images.',
    hide: 'Hide',
    back: 'Back',
    pluginRepoPh: 'owner/repo or words to search',
    pluginSearch: 'Search',
    pluginInstall: 'Install',
    pluginCheckUpdates: 'Check updates',
    pluginRestart: 'Restart Kerniq to load it.',
    pluginReady: 'The plugin was checked and is ready.',
    settingsSearch: 'Search settings',
    settingsNoMatch: 'No settings match.',
    restartAdmin: 'Restart as Administrator',
    pluginKit: 'Included with Kerniq',
    pluginUpdateReady: 'Update available',
    pluginRemove: 'Remove',
    pluginNoMatches: 'No plugins found.',
    scrollDown: 'Scroll to bottom',
    tempTip: 'Higher temperature makes replies more varied and less predictable. Lower keeps them closer to the most likely wording. 0.7 is the default.',
    providersEmpty: 'No providers yet. Check the base URL under API & model, then refresh.',
    toolsEmpty: 'No tools showed up. If you just added one, restart Kerniq and open this tab again.',
    pluginsEmpty: 'No plugins showed up. Put a plugin folder in plugins/ and it will appear here.',
    attachBlocked: 'Video, audio, and archives cannot be attached. Pick a text or source file instead.',
    fileDialogFailed: 'The folder picker did not open. Type the path in the field instead.',
    settingsFailed: 'Settings did not load. Kerniq may still be starting – wait a moment and open Settings again.',
    downloadFailed: 'That download did not start. Try again, or download a smaller folder.',
    nameTitle: 'Name',

    selectTool: 'Pick a tool on the left.\nIts options show up here.', selectPlugin: 'Pick a plugin to change its options.',
    noMatches: 'No matches', typeToSearch: 'Type to search project files',
    seconds: 'seconds', minutes: 'minutes', hours: 'hours',
    groupOutput: 'Reply',
    groupSend: 'Sending',
    groupChatTools: 'Chat tools',
    groupPlan: 'Plan and Act',
    groupSafety: 'Safety and language',
    approveAll: 'all – no prompts',
    pluginOn: 'on',
    pluginOff: 'off',
    pluginHidden: 'hidden',
    pluginHide: 'Hide from the list',
    pluginShow: 'Show in the list',
    pluginRemoveAsk: 'Delete this plugin? Its folder is removed.',
    skillsEmpty: 'No skills installed.',
    skillOn: 'Turn on',
    skillOff: 'Turn off',
    skillRemoveAsk: 'Delete this skill? A skill that lives in the workspace is not deleted here.',
    showHiddenPlugins: 'Show hidden plugins',
    langPacks: 'Language packs',
    fromProjectHint: 'Search files in the workspace',
    fromOutsideHint: 'Pick files from your computer',
    attachFolder: 'Attach a folder',
    attachFolderHint: 'A whole directory, not one file at a time',
    externalRo: 'Attached folders and files are read-only',
    externalRoTip: 'On: the agent can read folders and files attached from outside the workspace, and cannot change them. Off: it can change those attachments. Turning this off asks you to wait 3 seconds.',
    externalTitle: 'Allow changes outside the workspace',
    externalBody: 'Attached folders and files will no longer be read-only. The agent can change them. Wait 3 seconds, then confirm. Anything else keeps them read-only.',
    externalAllow: 'Allow changes',
    dbHost: 'Database host',
    dbPort: 'Database port',
    dbUser: 'Database user',
    dbPassword: 'Database password',
    dbName: 'Database name',
    dbSave: 'Create database and connect',
    dbTip: 'Kerniq creates the MySQL database. You do not create it first. Leave this empty to keep JSON files.',
    dbReady: 'Database is ready. Restart Kerniq so new chats use it.',
    browserSettings: 'These options stay in this browser. The API key is encrypted here and is not saved on the server.',
    windowsOpen: 'From another computer, open one of these addresses. 127.0.0.1 is only this machine.',
    proxyBypass: 'If this PC uses a proxy (for example 127.0.0.1:10809), add the server address to the proxy bypass list. The browser otherwise sends the page to the proxy, so it never arrives. A port test can still succeed.',
    tabInterface: 'Interface',
    interfaceSettings: 'Interface settings',
    prefsLocal: 'These options apply immediately and are stored in this project\'s settings.',
    groupMotion: 'Motion',
    animations: 'Animations',
    animationsTip: 'Transitions and motion effects. "Follow system" respects the reduce-motion setting of your operating system.',
    motionOn: 'On',
    motionAuto: 'Follow system',
    motionOff: 'Off',
    backgroundBlur: 'Background blur',
    backgroundBlurTip: 'On: dialogs blur the page and dim it slightly. Off: the page only dims, with no blur.',
    groupEditor: 'Editor',
    syntaxHl: 'Syntax highlighting',
    syntaxHlTip: 'Colour code in the editor. Turn it off for very large files.',
    runNote: 'The agent is running. Settings are read-only until it finishes.',
    stopAgent: 'Stop agent',
    groupReasoning: 'Reasoning',
    autoThink: 'Auto-expand reasoning',
    autoThinkTip: 'Open the reasoning block while the model is thinking and fold it again when it finishes. A block you open or close yourself is left alone.',
    groupLanguage: 'Language',
    uiLanguage: 'Interface language',
    langPacksBtn: 'Language packs…',
    groupStatus: 'Status bar',
    showFooter: 'Show status footer',
    groupStartup: 'Startup',
    uiAutostart: 'Start the UI when you sign in',
    uiAutostartTip: 'The Web UI starts in the background the next time you sign in on this computer. Nothing is sent off the machine. A second copy is not started while this page is open. Windows, Linux, and macOS each get their own sign-in entry. Turn it off here or with kerniq autostart off.',
    groupUpdates: 'Updates',
    uiUpdateKerniq: 'Auto-update Kerniq',
    uiUpdateKerniqTip: 'One check when Kerniq starts. A newer release is installed, then Kerniq restarts. Settings stay. Off skips that check.',
    uiUpdatePlugins: 'Auto-update plugins',
    uiUpdatePluginsTip: 'The same check looks at installed plugins. A newer release replaces that plugin. Kerniq restarts once if anything was installed.',
    groupNotifications: 'Notifications',
    showNotifications: 'Show notifications',
    autoDismissNotifications: 'Automatically dismiss notifications',
    autoDismissTip: 'On: notifications leave on their own. Off: they stay until you close them.',
    agentLabel: 'Agent',
    chats: 'Chats',
    newChatLong: 'New chat',
    editorLabel: 'Editor',
    modeToAgent: 'Switch to agent mode',
    modeToEditor: 'Switch to editor mode',
    groupAppearance: 'Appearance',
    colorTheme: 'Colour theme',
    colorThemeTip: 'Dark keeps colour quiet. Light uses stronger colour. System follows this computer.',
    themeDark: 'Dark',
    themeLight: 'Light',
    themeSystem: 'System',
    tintOn: 'Tint',
    tintOnTip: 'On: the interface uses a warm or cold tint. Off: neutral, and the tint choice is locked.',
    tintChoice: 'Warm or cold',
    tintChoiceTip: 'Warm is a warm grey. Cold is a cool grey. Auto follows the mode: agent is warm, editor is cold. Accent colours do not change.',
    tintWarm: 'Warm',
    tintAuto: 'Auto',
    tintCold: 'Cold',
    emptyChatTitle: 'Nothing in this chat yet',
    emptyChatBody: 'Ask the agent to edit a file, explain the code, or sketch the next change.',
    greetMorning: 'Good morning',
    greetDay: 'Good afternoon',
    greetEvening: 'Good evening',
    greetNight: 'Good night',
    sideSearchPh: 'Search chats',
    chipExplain: 'Explain the project',
    chipExplainPrompt: 'Explain how this project is structured and where to start reading.',
    chipBug: 'Find a bug',
    chipBugPrompt: 'Look through the project for a real bug and say how to fix it.',
    chipPlan: 'Plan a change',
    chipPlanPrompt: 'Plan the next change. Do not edit files until I agree.',
    chipTests: 'Run the tests',
    chipTestsPrompt: 'Run the tests and report what failed.',
    errorNext: 'You can send the request again. If the provider did not answer, open API & model and check the address.',
    groupLayout: 'Layout',
    workspaceLayout: 'Workspace layout',
    layoutTip: 'Agent only hides the editor: chats on the left, the conversation in the centre.',
    layoutEditorOpt: 'Editor + chat',
    layoutAgentOpt: 'Agent only',
    groupScale: 'Scale',
    uiScale: 'Interface scale',
    uiScaleTip: 'Size of the whole interface. Ctrl and the mouse wheel, or a trackpad pinch, changes this. Over the code field it changes only the code.',
    codeScale: 'Code scale',
    codeScaleTip: 'Size of the code field relative to the interface. 100% matches the interface.',
    aiDisclaimer: 'The model can be wrong. Check the answer before you rely on it.',
    groupServer: 'Server',
    bindHost: 'Bind host',
    bindHostTip: '127.0.0.1 = only this computer; 0.0.0.0 = every interface. Applied when Kerniq starts.',
    port: 'Port',
    serverMode: 'Server mode',
    serverModeTip: 'One Kerniq for every client. Chats are separated by a cookie. Models stay loaded and new work waits. Listens on 0.0.0.0 after a restart.',
    lanAccess: 'Allow LAN access',
    lanAccessTip: 'Bind 0.0.0.0 for LAN (also enabled by server mode)',
    logLevel: 'Console log level',
    logLevelTip: 'How much the terminal prints while UI runs',
    autoModelLoad: 'Decide load and unload automatically',
    autoModelLoadTip: 'Off: ask when another model is already loaded. On: apply the action below without asking.',
    modelLoadAction: 'When another model is loaded',
    loadAlongsideWorking: 'Load alongside the working model',
    unloadIdleAndLoad: 'Unload the idle model and load',
    unloadWorkingAndLoad: 'Unload the working model and load',
    notifyModelBusy: 'Show a busy notification',
    modelBusyNotice: 'Another model is loaded. This one was not loaded.',
    modelBusyWorking: 'A model is working. It was left loaded.',
    modelBusyIdle: 'An idle model is loaded. This one was not loaded.',
    storageJson: 'No database is connected. Chats and replies are stored in JSON.',
    queuedWork: 'Queued until the working model finishes.',
  },
};
let autoThink = false;     // open reasoning while the model thinks, fold it when it is done
let layoutMode = 'editor';
let desktopLayout = 'editor';
let uiLocale = 'en';
let uiLocaleWanted = 'en';
try { uiLocaleWanted = localStorage.getItem('kerniq.ui_locale') || 'en'; } catch (_) {}
function preferredLocale(explicit) {
  const want = String(explicit == null ? '' : explicit).trim();
  if (want) return want;
  let stored = '';
  try { stored = localStorage.getItem('kerniq.ui_locale') || ''; } catch (_) {}
  return stored || uiLocaleWanted || 'en';
}
let langPacks = {};
/* Counted phrases: a pack may give one form per plural category, separated by "|"
   ("файл прочитан|файла прочитано|файлов прочитано"). The form is chosen with Intl.PluralRules
   for the pack's language; a translation without "|" is used as is. */
let _pluralRules = null, _pluralLocale = '';
function pluralFormIndex(n, count) {
  try {
    if (!_pluralRules || _pluralLocale !== uiLocale) { _pluralRules = new Intl.PluralRules(uiLocale); _pluralLocale = uiLocale; }
  } catch (_) {
    _pluralRules = new Intl.PluralRules('en'); _pluralLocale = uiLocale;
  }
  const used = _pluralRules.resolvedOptions().pluralCategories;
  const order = ['zero', 'one', 'two', 'few', 'many', 'other'].filter(c => used.indexOf(c) >= 0);
  return Math.min(Math.max(order.indexOf(_pluralRules.select(n)), 0), count - 1);
}
function translatePlural(one, other, n) {
  const base = translate(n === 1 ? one : other);
  if (typeof base !== 'string' || base.indexOf('|') < 0) return base;
  const forms = base.split('|').map(s => s.trim());
  return forms[pluralFormIndex(n, forms.length)];
}
function translate(text) {
  const source = String(text == null ? '' : text);
  if (!source || uiLocale === 'en') return source;
  const pack = langPacks[uiLocale];
  const table = pack && pack.strings;
  if (table && table[source]) return table[source];
  return source;
}
function t(key) {
  return translate((UI_I18N.en && UI_I18N.en[key]) || key);
}
let providerCatalog = [];
let agentMode = 'act';
let modeAuto = true;
let liveModel = '';
let runModel = '';
let runSawPlan = false;
if (agentMode !== 'plan' && agentMode !== 'act') agentMode = 'act';
function applyUiLocale(locale) {
  const requested = String(locale || 'en').trim() || 'en';
  uiLocaleWanted = requested;
  uiLocale = (requested !== 'en' && langPacks[requested]) ? requested : 'en';
  document.querySelectorAll('[data-i18n]').forEach(el => {
    const k = el.getAttribute('data-i18n');
    if (k) el.textContent = t(k);
  });
  document.querySelectorAll('[data-i18n-title]').forEach(el => {
    const k = el.getAttribute('data-i18n-title');
    if (k) el.title = t(k);
  });
  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
    const k = el.getAttribute('data-i18n-placeholder');
    if (k) el.placeholder = t(k);
  });
  document.querySelectorAll('[data-i18n-tip]').forEach(el => {
    const k = el.getAttribute('data-i18n-tip');
    if (k) el.setAttribute('data-tip', t(k));
  });
  // settings tabs
  const tabMap = {
    agent: 'tabAgent', api: 'tabApi', prompt: 'tabPrompt', chat: 'tabChat',
    tools: 'tabTools', plugins: 'tabPlugins', reset: 'tabReset', interface: 'tabInterface',
    memory: 'tabMemory',
  };
  document.querySelectorAll('.stab').forEach(el => {
    const k = tabMap[el.dataset.tab];
    if (!k) return;
    const label = el.querySelector('.stab-tx');
    if (label) { label.textContent = t(k); el.title = label.textContent; }
    else el.textContent = t(k);
  });
  const ex = document.querySelector('#explorer h3 .grow');
  if (ex) ex.textContent = t(layoutMode === 'agent' ? 'chats' : 'explorer');
  if (typeof refreshLayoutLabels === 'function') refreshLayoutLabels();
  if (typeof refreshInterfaceControls === 'function') refreshInterfaceControls();
  refreshChatHeading();
  const nc = document.getElementById('btn-new-chat');
  if (nc) nc.textContent = '+ ' + t('newChat');
  const pr = document.getElementById('prompt');
  if (pr) pr.placeholder = t('promptPh');
  const ed = document.getElementById('editor');
  if (ed) ed.placeholder = '';
  const save = document.getElementById('btn-settings-save');
  if (save) save.textContent = t('save');
  const cancel = document.getElementById('btn-settings-cancel');
  if (cancel) cancel.textContent = t('cancel');
  const backBtn = document.getElementById('btn-settings-back');
  if (backBtn) { backBtn.title = t('back'); backBtn.setAttribute('aria-label', t('back')); }
  const benchHide = document.getElementById('bench-note-hide');
  if (benchHide) { benchHide.title = t('hide'); benchHide.setAttribute('aria-label', t('hide')); }
  const und = document.getElementById('btn-undo');
  if (und) { und.title = t('undo'); und.setAttribute('aria-label', t('undo')); }
  const red = document.getElementById('btn-redo');
  if (red) { red.title = t('redo'); red.setAttribute('aria-label', t('redo')); }
  const sav = document.getElementById('btn-save');
  if (sav) { sav.title = t('save'); sav.setAttribute('aria-label', t('save')); }
  const br = document.getElementById('btn-pick-ws');
  if (br) br.textContent = t('browse');
  const rm = document.getElementById('btn-refresh-models');
  if (rm) rm.textContent = t('refresh');
  const fr = document.getElementById('btn-factory-reset');
  if (fr) fr.textContent = t('factoryReset');
  const su = document.getElementById('btn-stop-ui');
  if (su) su.textContent = '⏹ ' + t('stopUi');
  const mp = document.getElementById('mode-plan');
  if (mp) mp.textContent = t('modePlan');
  const ma = document.getElementById('mode-act');
  if (ma) ma.textContent = t('modeAct');
  const cp = document.getElementById('composer-plan');
  if (cp) cp.textContent = t('modePlan');
  const ca = document.getElementById('composer-act');
  if (ca) ca.textContent = t('modeAct');
  if (typeof syncModeGlide === 'function') syncModeGlide();
  if (typeof renderProviderFields === 'function' && providerCatalog.length) {
    renderProviderFields(collectProviderDraft());
  }
  if (typeof renderPlan === 'function') renderPlan();
  if (typeof setFooterContext === 'function') setFooterContext(_lastPromptTokens, _modelContextLimit);
  if (typeof setFooterCompact === 'function') setFooterCompact();
  const mmc = document.getElementById('mm-cancel');
  if (mmc) mmc.textContent = t('cancel');
  const st = document.getElementById('agent-status');
  if (st && !running) st.textContent = t('ready');
  const unit = document.getElementById('s-timeout-unit');
  if (unit) {
    [...unit.options].forEach(o => {
      if (o.value === 's') o.textContent = t('seconds');
      if (o.value === 'm') o.textContent = t('minutes');
      if (o.value === 'h') o.textContent = t('hours');
    });
  }
  // Labels: only elements with data-i18n (no DOM surgery that duplicates text)
  document.querySelectorAll('.field > .lbl').forEach(lbl => {
    // If label has leftover duplicate text nodes from older builds, normalize once
    const tips = [...lbl.querySelectorAll('.info-tip')];
    const i18nSpans = [...lbl.querySelectorAll('[data-i18n]')];
    if (i18nSpans.length) {
      const key = i18nSpans[0].getAttribute('data-i18n');
      lbl.innerHTML = '';
      const span = document.createElement('span');
      span.setAttribute('data-i18n', key);
      span.textContent = t(key);
      lbl.appendChild(span);
      tips.forEach(tip => lbl.appendChild(tip));
    }
  });
  document.documentElement.lang = uiLocale;
  updateActionBtn();
  if (!running) setStatus(t('ready'), false);
  setFooterContext(null, _modelContextLimit);
  if (typeof syncComposePlanLock === 'function') syncComposePlanLock();
  if (typeof loadFolderUsage === 'function') loadFolderUsage();
  if (typeof paintEmptyCopy === 'function') paintEmptyCopy();
  requestAnimationFrame(() => { if (typeof syncAllSegs === 'function') syncAllSegs(); });
}
const LS_CHATS = 'kerniq_chats_v1';
const LS_PANEL = 'kerniq_panels_v1';

let settings = null;
let openTabs = [];
let activeTab = null;
let chats = [];
let activeChatId = null;
let running = false;
let sendLock = false;
let sendAbort = false;
function setRunLock(on) {
  document.body.classList.toggle('run-locked', !!on);
  ['btn-new-chat', 'side-new-chat', 'drawer-new'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.disabled = !!on;
  });
  if (typeof applyModeSwitch === 'function') applyModeSwitch();
  document.querySelectorAll('#view-settings input, #view-settings select, #view-settings textarea, #view-settings button').forEach(el => {
    if (el.id === 'btn-stop-ui' || el.closest('nav') || el.hasAttribute('data-keep-unlocked') ||
        el.classList.contains('twist') || el.closest('#tab-interface')) return;
    if (on) {
      if (el.dataset.lockPrev == null) el.dataset.lockPrev = el.disabled ? '1' : '0';
      el.disabled = true;
    } else if (el.dataset.lockPrev != null) {
      el.disabled = el.dataset.lockPrev === '1';
      delete el.dataset.lockPrev;
    }
  });
  if (!on && typeof syncSettingLocks === 'function') syncSettingLocks();
}
let currentRunId = null;
let streamingEnabled = true;
let generatingTokens = false;
let treeData = [];
let expanded = new Set(['']);
let settingsDirty = false;
let settingsHydrating = false;
let settingsBaseline = "";
function snapshotSettingsForm() {
  const ids = ['s-workspace','s-attachments','s-downloads','s-timeout','s-timeout-unit','s-undo-size','s-provider','s-base-url','s-api-token','s-api-temp','s-system','s-max-iter','s-api-max-tokens','s-api-context','s-model','s-include-tools','s-chat-streaming','s-chat-reasoning','s-chat-empty','s-chat-debug','s-chat-title','s-leave-venv','s-site-filter','s-site-filter-mode','s-site-filter-hosts'];
  const o = {};
  ids.forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    o[id] = el.type === 'checkbox' ? el.checked : el.value;
  });
  // component drafts
  o._tools = JSON.stringify(draftTools || {});
  o._plugins = JSON.stringify(draftPlugins || {});
  return JSON.stringify(o);
}
function recomputeSettingsDirty() {
  const cur = snapshotSettingsForm();
  settingsDirty = cur !== settingsBaseline;
  updateSettingsButtons();
}

let settingsSnapshot = null;
let undoStack = [];
let redoStack = [];
let undoLimit = 100;
let explorerCollapsed = false;
let chatCollapsed = false;
let componentsCache = { tools: [], plugins: [] };
let selectedToolId = null;
let selectedPluginId = null;
let draftTools = {};
let draftPlugins = {};
let footerEnabled = true;
let chatAttachments = [];
let mentionOpen = false;
let mentionStart = -1;


async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const t = await r.text();
  try { return JSON.parse(t); } catch { return { error: t }; }
}
function uid() { return Math.random().toString(36).slice(2) + Date.now().toString(36); }
function encodePath(p) {
  return String(p).split('/').map(encodeURIComponent).join('/');
}
/* ---------- markdown ----------
   Block parser + inline parser. Everything user-visible goes through esc(),
   links are scheme-checked, and renderMarkdown() never throws: on any
   internal error it falls back to escaped plain text. */
const MD_MAX_DEPTH = 6;
const MD_BULLET = '[-*+•·▪◦\\u2010-\\u2015\\u2212]';
const MD_LIST_RE = new RegExp('^(\\s*)(' + MD_BULLET + '|\\d{1,9}[.)])\\s+(.*)$');
const MD_HR_RE = /^\s{0,3}([-*_\u2010-\u2015\u2212])(?:\s*\1){2,}\s*$/;
const MD_HEAD_RE = /^\s{0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$/;
const MD_FENCE_RE = /^(\s{0,3})(`{3,}|~{3,})\s*([^\s`]*)[^`]*$/;
const MD_TSEP_RE = /^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const MD_QUOTE_RE = /^\s{0,3}>/;

function mdSafeUrl(u) {
  const s = String(u || '').trim();
  return /^(?:https?:\/\/|mailto:|#|\/|\.\.?\/)/i.test(s) ? s : '';
}

const PRISM_ALIAS = {
  js: 'javascript', mjs: 'javascript', cjs: 'javascript', jsx: 'javascript', node: 'javascript',
  ts: 'typescript', tsx: 'typescript',
  py: 'python', python3: 'python',
  sh: 'bash', shell: 'bash', zsh: 'bash', console: 'bash',
  ps1: 'powershell', pwsh: 'powershell',
  html: 'markup', xml: 'markup', svg: 'markup', vue: 'markup',
  yml: 'yaml', md: 'markdown', jsonc: 'json', json5: 'json',
  'c++': 'cpp', cxx: 'cpp', cc: 'cpp', 'c#': 'csharp', cs: 'csharp',
  rs: 'rust', golang: 'go', scss: 'css', less: 'css',
};
function highlightCode(text, lang) {
  const src = String(text == null ? '' : text);
  let l = String(lang || '').toLowerCase();
  l = PRISM_ALIAS[l] || l;
  try {
    const P = window.Prism;
    if (P && P.languages && P.languages[l] && src.length < 200000 && !/[^\n]{4000}/.test(src)) {
      return P.highlight(src, P.languages[l], l);
    }
  } catch (_) { /* fall through to plain text */ }
  return esc(src);
}

function mdInlineEmph(s) {
  s = s.replace(/\*\*\*(?=\S)([\s\S]*?\S)\*\*\*/g, '<strong><em>$1</em></strong>');
  s = s.replace(/\*\*(?=\S)([\s\S]*?\S)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^\w])__(?=\S)([\s\S]*?\S)__(?!\w)/g, '$1<strong>$2</strong>');
  s = s.replace(/~~(?=\S)([\s\S]*?\S)~~/g, '<del>$1</del>');
  s = s.replace(/(^|[^\w*])\*(?=[^\s*])([^*\n]*?[^\s*])\*(?!\*)/g, '$1<em>$2</em>');
  s = s.replace(/(^|[^\w])_(?=[^\s_])([^_\n]*?[^\s_])_(?!\w)/g, '$1<em>$2</em>');
  return s;
}
function mdFileRef(p) {
  const path = String(p).trim();
  return '<a href="#" class="file-ref" data-path="' + esc(path) + '">' + esc(path) + '</a>';
}
function inlineMd(src) {
  const stash = [];
  const keep = (html) => '\u0000' + (stash.push(html) - 1) + '\u0001';
  let s = String(src == null ? '' : src).replace(/[\u0000\u0001]/g, '');
  // 1. things that must not be touched by emphasis: code spans, file refs
  s = s.replace(/(`+)([\s\S]*?[^`])\1(?!`)/g, (m, ticks, body) =>
    keep('<code>' + esc(body.replace(/^ (.*) $/, '$1')) + '</code>'));
  s = s.replace(/\[\[file:([^\]]+)\]\]/g, (m, p) => keep(mdFileRef(p)));
  s = s.replace(/\[\[setting:([A-Za-z0-9_-]+):([A-Za-z0-9_-]+)(?:\|([^\]]+))?\]\]/g, (m, tab, id, label) =>
    keep('<button type="button" class="settings-link" data-tab="' + esc(tab) + '" data-focus="' + esc(id) + '">' + esc(label || id) + '</button>'));
  s = s.replace(/\[([^\]\n]+)\]\(kerniq:\/\/settings\/([A-Za-z0-9_-]+)\/([A-Za-z0-9_-]+)\)/g, (m, text, tab, id) =>
    keep('<button type="button" class="settings-link" data-tab="' + esc(tab) + '" data-focus="' + esc(id) + '">' + esc(text) + '</button>'));
  s = esc(s);
  // 2. links, images (shown as links), autolinks, bare urls
  s = s.replace(/!?\[([^\]\n]+)\]\(([^)\s]+)(?:\s+&quot;[^)]*&quot;)?\)/g, (m, text, url) => {
    const u = mdSafeUrl(url);
    const inner = mdInlineEmph(text);
    if (!u) return inner;
    return keep('<a href="' + u + '" target="_blank" rel="noopener noreferrer">' + inner + '</a>');
  });
  s = s.replace(/&lt;(https?:\/\/(?:(?!&gt;)\S)+)&gt;/g, (m, url) =>
    keep('<a href="' + url + '" target="_blank" rel="noopener noreferrer">' + url + '</a>'));
  s = s.replace(/(^|[\s(])(https?:\/\/[^\s<]+)/g, (m, pre, url) => {
    let tail = '';
    const tm = url.match(/(?:[.,;:!?)\]]|&quot;|&#39;|&gt;|&lt;)+$/);
    if (tm) { tail = tm[0]; url = url.slice(0, url.length - tail.length); }
    if (!url) return m;
    return pre + keep('<a href="' + url + '" target="_blank" rel="noopener noreferrer">' + url + '</a>') + tail;
  });
  // 3. emphasis
  s = mdInlineEmph(s);
  // 4. restore
  for (let n = 0; n < 4 && s.indexOf('\u0000') >= 0; n++) {
    s = s.replace(/\u0000(\d+)\u0001/g, (m, i) => stash[+i] != null ? stash[+i] : '');
  }
  return s;
}

function mdSplitRow(row) {
  let s = row.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|') && !s.endsWith('\\|')) s = s.slice(0, -1);
  const cells = [];
  let cur = '', inCode = false;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '\\' && s[i + 1] === '|') { cur += '|'; i++; }
    else if (ch === '`') { inCode = !inCode; cur += ch; }
    else if (ch === '|' && !inCode) { cells.push(cur.trim()); cur = ''; }
    else cur += ch;
  }
  cells.push(cur.trim());
  return cells;
}
function mdTable(rows) {
  const list = rows.filter(r => r.trim());
  if (!list.length) return '';
  const hasSep = list.length > 1 && MD_TSEP_RE.test(list[1]) && /-/.test(list[1]);
  const align = hasSep ? mdSplitRow(list[1]).map(c => {
    const l = c.startsWith(':'), r = c.endsWith(':');
    return l && r ? 'center' : r ? 'right' : l ? 'left' : '';
  }) : [];
  const cols = Math.max.apply(null, list.map(r => mdSplitRow(r).length));
  const cell = (tag, text, idx) => {
    const a = align[idx] ? ' style="text-align:' + align[idx] + '"' : '';
    return '<' + tag + a + '>' + inlineMd(text || '') + '</' + tag + '>';
  };
  const row = (tag, r) => {
    const cells = mdSplitRow(r);
    while (cells.length < cols) cells.push('');
    return '<tr>' + cells.slice(0, cols).map((c, i) => cell(tag, c, i)).join('') + '</tr>';
  };
  let html = '<div class="table-wrap"><table class="md-table">';
  let bodyRows = list;
  if (hasSep) {
    html += '<thead>' + row('th', list[0]) + '</thead>';
    bodyRows = list.slice(2);
  }
  html += '<tbody>' + bodyRows.filter(r => !(MD_TSEP_RE.test(r) && /-/.test(r))).map(r => row('td', r)).join('') + '</tbody></table></div>';
  return html;
}
function parseFileLinks(html) {
  return html.replace(/\[\[file:([^\]]+)\]\]/g, (_, p) => mdFileRef(p));
}

function mdCodeBlock(body, lang) {
  const l = String(lang || '').toLowerCase();
  const lines = body.split('\n');
  // models often wrap a plain table in a code fence: render it as a table
  if ((!l || l === 'md' || l === 'markdown' || l === 'text' || l === 'table') &&
      lines.some(x => MD_TSEP_RE.test(x) && /-/.test(x) && x.indexOf('|') >= 0) &&
      lines.every(x => !x.trim() || /^\s*\|.*\|\s*$/.test(x))) {
    return mdTable(lines);
  }
  return '<div class="code-block"><div class="code-head"><span class="code-lang">' + esc(lang || '') + '</span>' +
    '<button type="button" class="copy-btn" data-copy>' + esc(translate('Copy')) + '</button></div>' +
    '<pre class="md-code"><code>' + highlightCode(body, lang) + '</code></pre></div>';
}

function mdIsBlockStart(L) {
  return MD_FENCE_RE.test(L) || MD_HEAD_RE.test(L) || MD_HR_RE.test(L) ||
    MD_QUOTE_RE.test(L) || MD_LIST_RE.test(L) || /^\s*\|.+\|/.test(L);
}
const mdTabs = (L) => L.replace(/^\t+/, (m) => '    '.repeat(m.length));
function mdMinIndent(lines) {
  let min = Infinity;
  for (const L of lines) {
    if (!L.trim()) continue;
    const n = L.match(/^ */)[0].length;
    if (n < min) min = n;
  }
  return min === Infinity ? 0 : min;
}

function mdList(lines, start, depth) {
  const first = mdTabs(lines[start]).match(MD_LIST_RE);
  const base = first[1].length;
  const ordered = /\d/.test(first[2][0]);
  const startNum = ordered ? parseInt(first[2], 10) : 1;
  const items = [];
  let cur = null, inFence = false, fenceCh = '', fenceLen = 0;
  let j = start;
  while (j < lines.length) {
    const L = mdTabs(lines[j]);
    if (inFence) {
      cur.body.push(L);
      const cm = L.match(/^\s*(`{3,}|~{3,})\s*$/);
      if (cm && cm[1][0] === fenceCh && cm[1].length >= fenceLen) inFence = false;
      j++; continue;
    }
    if (!L.trim()) {
      let k = j + 1;
      while (k < lines.length && !lines[k].trim()) k++;
      if (k >= lines.length) break;
      const N = mdTabs(lines[k]);
      const nm = N.match(MD_LIST_RE);
      const nIndent = N.match(/^ */)[0].length;
      const sameKind = nm && (/\d/.test(nm[2][0]) === ordered);
      if (nIndent > base + 1 || (sameKind && nIndent <= base + 1 && nIndent >= base)) {
        if (cur) cur.body.push('');
        j++; continue;
      }
      break;
    }
    const m = L.match(MD_LIST_RE);
    const indent = L.match(/^ */)[0].length;
    if (m && indent <= base + 1) {
      if (/\d/.test(m[2][0]) !== ordered) break;
      cur = { text: m[3], body: [] };
      items.push(cur);
      j++; continue;
    }
    if (!cur) break;
    if (indent > base + 1) {
      const fm = L.match(/^\s*(`{3,}|~{3,})/);
      if (fm) { inFence = true; fenceCh = fm[1][0]; fenceLen = fm[1].length; }
      cur.body.push(L);
      j++; continue;
    }
    // un-indented, non-item line: lazy continuation unless it starts a block
    const prevBlank = cur.body.length && !cur.body[cur.body.length - 1].trim();
    if (prevBlank || mdIsBlockStart(L)) break;
    cur.body.push('  ' + L.trim());
    j++;
  }
  const tag = ordered ? 'ol' : 'ul';
  let html = '<' + tag + (ordered && startNum !== 1 ? ' start="' + startNum + '"' : '') + '>';
  for (const it of items) {
    let text = it.text, cls = '';
    const task = text.match(/^\[( |x|X)\]\s+/);
    if (task) {
      cls = ' class="task"';
      text = '\u0003' + (task[1] === ' ' ? 'todo' : 'done') + '\u0003' + text.slice(task[0].length);
    }
    const bodyLines = it.body.slice();
    const cut = mdMinIndent(bodyLines);
    const dedented = bodyLines.map(x => x.slice(Math.min(cut, x.match(/^ */)[0].length)));
    let inner = mdBlocks([text].concat(dedented), depth + 1);
    inner = inner.replace(/^<p>([\s\S]*?)<\/p>/, '$1');
    inner = inner.replace(/\u0003(todo|done)\u0003/, '<span class="task-box $1" aria-hidden="true"></span>');
    html += '<li' + cls + '>' + inner + '</li>';
  }
  return { html: html + '</' + tag + '>', next: j };
}

function mdBlocks(lines, depth) {
  if (depth > MD_MAX_DEPTH) {
    return '<p>' + lines.map(inlineMd).join('<br/>') + '</p>';
  }
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }

    // fenced code (unclosed fences run to the end: friendly to streaming)
    const fm = line.match(MD_FENCE_RE);
    if (fm) {
      const indent = fm[1].length, ch = fm[2][0], len = fm[2].length, lang = fm[3] || '';
      const buf = [];
      i++;
      while (i < lines.length) {
        const cm = lines[i].match(/^\s{0,3}(`{3,}|~{3,})\s*$/);
        if (cm && cm[1][0] === ch && cm[1].length >= len) { i++; break; }
        buf.push(indent ? lines[i].replace(new RegExp('^ {0,' + indent + '}'), '') : lines[i]);
        i++;
      }
      out.push(mdCodeBlock(buf.join('\n'), lang));
      continue;
    }
    // horizontal rule (before lists: "- - -", "***")
    if (MD_HR_RE.test(line)) { out.push('<hr/>'); i++; continue; }
    // heading
    const hm = line.match(MD_HEAD_RE);
    if (hm) {
      const lvl = Math.min(hm[1].length + 2, 6);
      out.push('<h' + lvl + '>' + inlineMd(hm[2]) + '</h' + lvl + '>');
      i++; continue;
    }
    // table
    const next = lines[i + 1];
    if (line.indexOf('|') >= 0 && next !== undefined && MD_TSEP_RE.test(next) && /-/.test(next) && next.indexOf('|') >= 0 ||
        /^\s*\|.+\|/.test(line)) {
      const buf = [];
      while (i < lines.length && lines[i].trim() && lines[i].indexOf('|') >= 0) { buf.push(lines[i]); i++; }
      out.push(mdTable(buf));
      continue;
    }
    // blockquote
    if (MD_QUOTE_RE.test(line)) {
      const buf = [];
      while (i < lines.length && MD_QUOTE_RE.test(lines[i])) { buf.push(lines[i].replace(/^\s{0,3}>\s?/, '')); i++; }
      out.push('<blockquote>' + mdBlocks(buf, depth + 1) + '</blockquote>');
      continue;
    }
    // lists (nested, ordered, tasks)
    if (MD_LIST_RE.test(mdTabs(line))) {
      const r = mdList(lines, i, depth);
      out.push(r.html);
      i = Math.max(r.next, i + 1);
      continue;
    }
    // paragraph
    const para = [lines[i]];
    i++;
    while (i < lines.length && lines[i].trim() && !mdIsBlockStart(lines[i])) { para.push(lines[i]); i++; }
    out.push('<p>' + para.map(l => inlineMd(l.replace(/\s+$/, ''))).join('<br/>') + '</p>');
  }
  return out.join('\n');
}

// Markdown output is cached by source text: finished messages repeat the same
// content on every streaming frame and must not re-render each time.
const _mdCache = new Map();
const _MD_CACHE_MAX = 240;
function renderMarkdown(text) {
  const src = String(text == null ? '' : text);
  const hit = _mdCache.get(src);
  if (hit !== undefined) return hit;
  let html;
  try {
    const raw = src.replace(/\r\n?/g, '\n').replace(/\u00a0/g, ' ');
    html = mdBlocks(raw.split('\n'), 0);
  } catch (err) {
    try { console.error('markdown render failed:', err); } catch (_) {}
    html = '<p style="white-space:pre-wrap">' + esc(src) + '</p>';
  }
  if (src.length <= 65536) {
    if (_mdCache.size >= _MD_CACHE_MAX) {
      const oldest = _mdCache.keys().next().value;
      if (oldest !== undefined) _mdCache.delete(oldest);
    }
    _mdCache.set(src, html);
  }
  return html;
}


/* ---------- syntax highlight (Prism) ---------- */
function langFromPath(path) {
  const name = String(path || '').split(/[\\/]/).pop().toLowerCase();
  if (name === '.env' || name.startsWith('.env.')) return 'bash';
  if (name === 'dockerfile' || name === 'makefile') return 'bash';
  const ext = name.indexOf('.') >= 0 ? name.split('.').pop() : '';
  const map = {
    py: 'python', pyw: 'python',
    js: 'javascript', mjs: 'javascript', cjs: 'javascript', jsx: 'javascript',
    ts: 'typescript', tsx: 'typescript',
    json: 'json', jsonc: 'json',
    sh: 'bash', bash: 'bash', zsh: 'bash', env: 'bash',
    ps1: 'powershell', psm1: 'powershell',
    html: 'markup', htm: 'markup', xml: 'markup', svg: 'markup', vue: 'markup',
    css: 'css', scss: 'css', less: 'css',
    md: 'markdown', markdown: 'markdown',
    yml: 'yaml', yaml: 'yaml',
    rs: 'rust', go: 'go', java: 'java',
    c: 'c', h: 'c', cpp: 'cpp', cc: 'cpp', cxx: 'cpp', hpp: 'cpp',
    cs: 'csharp', sql: 'sql',
  };
  return map[ext] || 'none';
}

