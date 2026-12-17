// Builds the synthetic feedback dataset (US-060) from the hand-written texts
// below. Every text was written by Claude Code for this fixture: nothing comes
// from a real customer, and this script calls no API. It only assigns ids,
// dates, sources, segments and NPS scores with a seeded random generator, so
// running it again produces the same bytes.
//
//   node evals/fixtures/feedback/build_dataset.mjs
//
// Outputs (next to this file):
//   saas_feedback_synthetic.csv  what the app imports (no labels)
//   saas_feedback_labels.csv     the answer key: id -> planted theme
//
// In a theme list, "=N" means an exact duplicate of item N (0-based) of the
// same list: same text, source and segment, submitted again a day later.

import { writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));

// --- seeded random ---------------------------------------------------------
function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const rand = mulberry32(20261217);
const pick = (weights) => {
  const entries = Object.entries(weights);
  const total = entries.reduce((s, [, w]) => s + w, 0);
  let r = rand() * total;
  for (const [key, w] of entries) {
    r -= w;
    if (r < 0) return key;
  }
  return entries[entries.length - 1][0];
};
const randInt = (lo, hi) => lo + Math.floor(rand() * (hi - lo + 1));
function shuffle(list) {
  const out = [...list];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(rand() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

// --- planted themes ----------------------------------------------------------
// novShare: share of the theme's rows dated in November 2026 (the "current"
// period); the rest is October 2026 (the "previous" period).
const THEMES = [
  {
    key: 'T1',
    name: 'Slow dashboard and reports',
    novShare: 0.65,
    sources: { ticket: 4, nps: 3, review: 3 },
    segments: { smb: 3, 'mid-market': 4, enterprise: 3 },
    texts: [
      'The dashboard takes almost a minute to load every morning.',
      'Dashboard is painfully slow since the last update.',
      'Reports page keeps spinning and never finishes loading.',
      'Opening a project with 200 tasks freezes the browser tab.',
      'O painel demora muito para carregar, às vezes mais de 30 segundos.',
      'Desde a última atualização o sistema ficou muito lento.',
      'The weekly report times out when I pick more than three months.',
      'Everything is slow after 9am, I guess when everyone logs in.',
      'Filtering the task list takes 10 seconds each time I change a filter.',
      'A página de relatórios trava quando escolho o ano inteiro.',
      'Great features but the app is too slow to use during meetings.',
      'Loading the board view is so slow that my team went back to spreadsheets.',
      'Muito lento. Cada clique demora para responder.',
      'Search results take forever to show up.',
      'The timeline view lags when I drag a task.',
      'O dashboard fica carregando e depois mostra erro de tempo esgotado.',
      'Please fix performance, the home dashboard is unusable on Mondays.',
      'Our account has a lot of projects and every page is slow now.',
      'Report generation got slower every month this year.',
      'Abrir um projeto grande leva quase um minuto.',
      'I get a gateway timeout when exporting the monthly report view.',
      'The app feels sluggish compared to last year.',
      'Lentidão no carregamento dos gráficos do painel principal.',
      'Charts on the dashboard load one by one, very slowly.',
      'Switching between projects takes too long.',
      'Performance is the only reason I would not recommend it.',
      'A busca está lenta demais, preciso esperar vários segundos.',
      'Dashboard widgets show a loading icon for minutes.',
      'Slow, slow, slow. The reports tab is the worst.',
      'O sistema fica lento quando a equipe toda está conectada.',
      'Page load times are getting worse as our data grows.',
      'The task board freezes when a column has many cards.',
      'I like the product, but waiting for the dashboard every day is frustrating.',
      'Relatórios mensais demoram demais para abrir.',
      'Loading spinners everywhere. Please make it faster.',
      'Our managers complain the dashboard is too slow to present in meetings.',
      'Tela inicial muito lenta, principalmente de manhã.',
      'Time to first paint on the dashboard is over 20 seconds for us.',
      'The portfolio view never loads for accounts with many projects.',
      'Navegar entre as abas é lento e às vezes trava.',
      'Saving a task takes a few seconds, it used to be instant.',
      'Every report I open takes ages.',
      'Desempenho ruim no painel desde outubro.',
      'The calendar view is very slow with recurring tasks.',
      'Our team lost time this week just waiting for pages to load.',
      'O carregamento do quadro de tarefas está muito demorado.',
      'Dashboard performance needs urgent attention.',
      'It is slow on a good connection, so it is not my internet.',
      'Relatório anual nunca termina de carregar.',
      'Slow reports make the monthly review painful.',
      'Loading a filtered view of overdue tasks takes about 40 seconds.',
      '=0',
      '=1',
      '=4',
      '=13',
    ],
  },
  {
    key: 'T2',
    name: 'Billing surprises and invoices',
    novShare: 0.5,
    sources: { ticket: 6, nps: 2, review: 2 },
    segments: { smb: 6, 'mid-market': 3, enterprise: 1 },
    texts: [
      'I was charged twice this month.',
      'My card was billed for seats we removed last month.',
      'Fui cobrado duas vezes na mesma fatura.',
      'The price went up and nobody told us in advance.',
      'The invoice does not show which users we are paying for.',
      'Cobrança de usuários que já foram desativados.',
      'I cannot download past invoices as PDF.',
      'Why did my plan renew annually when I chose monthly?',
      'A fatura veio com valor diferente do plano contratado.',
      'Refund for the duplicate charge is taking weeks.',
      'Billing page is confusing, I cannot tell what I will pay next month.',
      'We were billed for a full month after cancelling on day 2.',
      'O aumento de preço não foi comunicado.',
      'Invoices are missing our company tax number.',
      'Too expensive for a small team after the price change.',
      'Não consigo alterar o cartão de crédito na página de pagamento.',
      'The trial ended and we were charged without a reminder.',
      'Prorated charges make no sense on the invoice.',
      'Estou pagando por assentos que não uso.',
      'Please send an email before renewing the annual plan.',
      'I need the invoice in our company name, not mine.',
      'Billing support took five days to answer a simple question.',
      'Cobraram o plano anual sem eu autorizar.',
      'The seat count on the invoice is higher than our real team.',
      'Unexpected charge after downgrading to the free plan.',
      'A nota fiscal não aparece para download.',
      'Price increase of 30 percent with one week notice is not fair.',
      'Cannot find where to cancel the subscription.',
      'Fatura com cobrança de impostos errada.',
      'We were double charged after updating the payment method.',
      'Paying per seat is hard to predict for a small agency.',
      'O reembolso ainda não caiu na conta.',
      'Invoice dates do not match the billing cycle.',
      'Charged for add-ons we never enabled.',
      'Página de cobrança não explica o que é cobrado.',
      'I removed two users and the bill did not change.',
      'Renewal reminder never arrived, then a big charge appeared.',
      'Plano ficou caro demais depois do reajuste.',
      'Billing history only shows the last three months.',
      'The checkout charged us in dollars instead of reais.',
      'Cobrança em dólar, esperava em reais.',
      'Need a clear breakdown per seat on each invoice.',
      'Duplicate invoice emails confuse our finance team.',
      '=0',
      '=2',
      '=5',
    ],
  },
  {
    key: 'T3',
    name: 'Mobile app crashes and offline sync',
    novShare: 0.5,
    sources: { ticket: 2, nps: 1, review: 6 },
    segments: { smb: 4, 'mid-market': 4, enterprise: 2 },
    texts: [
      'The Android app crashes as soon as I open a task.',
      'App closes by itself on my iPhone after the update.',
      'O aplicativo fecha sozinho quando abro um projeto.',
      'Changes I made offline disappeared when I got signal back.',
      'Mobile app keeps crashing, one star until it is fixed.',
      'Sync between phone and web is unreliable.',
      'O app no celular não sincroniza com a versão web.',
      'Lost my notes after editing on the plane, offline mode is broken.',
      'Crashes every time I attach a photo from the camera.',
      'Aplicativo trava ao anexar foto.',
      'The iOS app freezes on the login screen.',
      'Tasks completed on mobile show as open on desktop.',
      'Depois da atualização o app Android não abre mais.',
      'Offline edits create duplicate tasks after syncing.',
      'Mobile app is unusable, it crashes several times a day.',
      'O modo offline perdeu minhas alterações.',
      'App crashes when switching between workspaces.',
      'The tablet app crashes in landscape mode.',
      'Notifications open the app and then it crashes.',
      'Sincronização falha quando a internet oscila.',
      'Comments written on mobile never reach the web version.',
      'App do iPhone travando direto.',
      'The app crashed and I lost a long comment I was typing.',
      'Offline mode says saved but nothing is saved.',
      'Android version crashes on startup on older phones.',
      'O aplicativo fecha ao rolar a lista de tarefas.',
      'Please fix the mobile crashes, the web is fine.',
      'Sync conflict messages appear every day on my phone.',
      'App mobile perde dados quando fico sem sinal.',
      'Crashes when uploading a file larger than a few megabytes.',
      'Since the last release the app closes when I open the calendar.',
      'Mobile app shows old data until I reinstall it.',
      'Aplicativo instável, fecha várias vezes por dia.',
      'Editing a task offline and online at the same time loses one of the edits.',
      'The phone app crashes whenever I rotate the screen.',
      'Sync on mobile takes minutes after I reconnect.',
      '=0',
      '=4',
    ],
  },
  {
    key: 'T4',
    name: 'CSV export and reporting gaps',
    novShare: 0.45,
    sources: { ticket: 5, nps: 2, review: 3 },
    segments: { smb: 2, 'mid-market': 5, enterprise: 3 },
    texts: [
      'CSV export does not include custom fields.',
      'Exported CSV breaks accents, São Paulo becomes garbage.',
      'A exportação em CSV não traz os campos personalizados.',
      'I need to schedule a weekly report by email.',
      'Export misses the time tracking column.',
      'O CSV exportado vem com acentos quebrados.',
      'There is no way to export comments with the tasks.',
      'Reports cannot be filtered by client.',
      'Exportação para Excel corta as datas.',
      'We need an export with subtasks, not only parent tasks.',
      'Export limit of 1000 rows is too low for our account.',
      'Relatório não permite agrupar por cliente.',
      'The CSV uses commas inside fields without quotes, Excel splits the columns.',
      'Dates in the export use the American format.',
      'Não dá para agendar o envio do relatório semanal.',
      'Custom report builder is too limited.',
      'Exported file has no column for the assignee email.',
      'Preciso exportar as horas lançadas por projeto.',
      'Cannot export the dashboard charts to share with the board.',
      'The export ignores the filters I applied.',
      'Exportação ignora os filtros aplicados.',
      'No API or export for archived projects.',
      'We copy data by hand because the export is incomplete.',
      'Relatórios muito básicos para gestão de portfólio.',
      'Export should keep the same column order every time.',
      'Time report export rounds hours wrong.',
      'Falta exportar os comentários junto com as tarefas.',
      'Please add PDF export for client reports.',
      'CSV export has the wrong encoding for Excel on Windows.',
      '=0',
      '=1',
    ],
  },
  {
    key: 'T5',
    name: 'SSO, 2FA and login problems',
    novShare: 0.55,
    sources: { ticket: 7, nps: 2, review: 1 },
    segments: { smb: 1, 'mid-market': 3, enterprise: 8 },
    texts: [
      'SAML SSO with our identity provider fails for new users.',
      'We need SSO on the plan we already pay for.',
      'O login com SSO falha para usuários novos.',
      'Two-factor codes arrive too late and expire.',
      'Users get logged out every hour.',
      'Não recebo o código de verificação de dois fatores.',
      'SCIM provisioning does not remove deactivated users.',
      'Our security team requires enforced 2FA for all members.',
      'Sessão expira toda hora e perco o que estava fazendo.',
      'SSO login loops back to the login page.',
      'Cannot reset my password, the link has already expired.',
      'Login via Google stopped working for part of our team.',
      'Precisamos de SSO obrigatório para todos os usuários.',
      'Session timeout is too short for long planning sessions.',
      'Authenticator app codes are rejected as invalid.',
      'O link de redefinição de senha não funciona.',
      'Audit log does not show failed login attempts.',
      'Enterprise SSO setup docs are outdated.',
      'Fico preso no loop de login do SSO.',
      'New hires cannot join because SSO assigns the wrong role.',
      'We cannot enforce SSO without blocking our contractors.',
      'Login lento e às vezes dá erro de autenticação.',
      'Backup codes for 2FA are not accepted.',
      'Logging in on a new device always asks for 2FA twice.',
      '=0',
    ],
  },
  {
    key: 'T6',
    name: 'Confusing onboarding and setup',
    novShare: 0.5,
    sources: { ticket: 3, nps: 4, review: 3 },
    segments: { smb: 5, 'mid-market': 3, enterprise: 2 },
    texts: [
      'Setting up the first project was confusing, no guide at all.',
      'Não entendi como começar, falta um tutorial.',
      'Importing our spreadsheet during setup failed without an error message.',
      'Too many settings on day one, I did not know what to choose.',
      'A configuração inicial é complicada para quem nunca usou.',
      'Inviting my team was hard to find.',
      'The empty dashboard after signup does not tell me what to do next.',
      'Onboarding emails are generic and do not help.',
      'Levei uma semana para configurar o espaço de trabalho.',
      'I wish there were templates for common project types.',
      'The import from spreadsheet mapped the columns wrong.',
      'Primeiro acesso confuso, muitas opções.',
      'Our new hires struggle to learn the tool without training.',
      'No sample project to explore before adding real data.',
      'Importação da planilha falhou na configuração.',
      'The setup checklist disappears before I finish it.',
      'Hard to understand the difference between workspaces and projects.',
      'Faltam modelos prontos de projeto.',
      'Setup video is too long and outdated.',
      '=0',
    ],
  },
  {
    key: 'T7',
    name: 'Chat and calendar integrations failing',
    novShare: 0.2,
    sources: { ticket: 6, nps: 1, review: 3 },
    segments: { smb: 3, 'mid-market': 4, enterprise: 3 },
    texts: [
      'Slack notifications stopped arriving last week.',
      'Calendar sync creates duplicate events.',
      'A integração com o Slack parou de enviar notificações.',
      'Google Calendar integration disconnects every few days.',
      'Integração com o calendário duplica os eventos.',
      'Due dates do not show in Outlook after connecting it.',
      'The Slack app posts to the wrong channel.',
      'Webhooks fail silently, we only notice days later.',
      'Integração com o Teams não funciona.',
      'Reconnecting the calendar integration deletes old events.',
      'Zapier trigger stopped firing for new tasks.',
      'Notificações do Slack chegam atrasadas.',
      'Calendar events keep the old time after I change the due date.',
      'Integration settings page shows connected but nothing syncs.',
      'A sincronização com a agenda apaga eventos.',
    ],
  },
  {
    key: 'T8',
    name: 'Dark mode and accessibility',
    novShare: 0.5,
    sources: { review: 1 },
    segments: { smb: 4, 'mid-market': 4, enterprise: 2 },
    texts: [
      'Please add a dark mode, the white screen hurts at night.',
      'Falta modo escuro.',
      'Text is too small and there is no way to increase it.',
      'Low contrast gray text is hard to read.',
      'Dark mode would make this five stars.',
      'O contraste das cores dificulta a leitura.',
      'Keyboard navigation does not work in the task board.',
      'Screen reader does not announce task status.',
      'Queria poder aumentar o tamanho da fonte.',
      'Needs a dark theme for late work.',
    ],
  },
];

// Singletons that do not form a theme: real-sounding feedback, one of a kind.
const OTHER = [
  'Would love a native Linux desktop app.',
  'Gostaria de poder mudar a cor das etiquetas.',
  'The new logo looks great.',
  'Support was quick and friendly when I asked about permissions.',
  'Can you add a Gantt chart?',
  'Seria bom ter uma versão em espanhol.',
  'I use it every day for my freelance work, very happy.',
  'Please allow emojis in project names.',
  'O suporte resolveu meu problema rapidamente.',
  'We would like a read-only guest role for clients.',
  'Recurring tasks should allow every second Tuesday.',
  'Love the keyboard shortcuts.',
  'Gostaria de anexar arquivos pelo e-mail.',
  'Feature request: task dependencies across projects.',
  'The changelog is helpful, thanks for keeping it updated.',
  'Can we pin favorite projects to the sidebar?',
  'Ótimo produto, uso com toda a equipe.',
  'Add a way to archive many tasks at once.',
  'The tooltips are well written.',
  'Gostaria de um widget para a tela inicial do celular.',
  'Please add time zones per user in the task view.',
  'Your status page helped during the outage, thanks.',
  'Muito bom para organizar as entregas do mês.',
  'Would pay more for an AI summary of each project.',
  'The kanban colors are nice.',
  'Queria poder duplicar um projeto com as tarefas.',
  'Easy to use, my team adopted it in a day.',
  'Add a public roadmap so we can vote on features.',
  'Bom custo-benefício para equipes pequenas.',
  'Please support markdown tables in task descriptions.',
];

// Noise: too short or without content. Repeats are intentional.
const NOISE = [
  'ok', 'ok', 'ok', 'teste', 'teste', 'test', 'n/a', '-', '.', 'asdf',
  'good', 'bom', 'nada', 'nothing', 'no comments', 'sem comentários', '10',
  'x', '...', 'lorem ipsum', 'aaa', 'hi', 'tudo certo', 'fine', '?',
  'nope', 'sim', 'no', 'idk', 'n.a.',
];

// --- build -----------------------------------------------------------------
const OCT_DAYS = 31;
const NOV_DAYS = 30;
const date = (month, day) =>
  `2026-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
const randomDate = (inNovember) =>
  inNovember ? date(11, randInt(1, NOV_DAYS)) : date(10, randInt(1, OCT_DAYS));
const nextDay = (iso) => {
  const [, m, d] = iso.split('-').map(Number);
  const last = m === 10 ? OCT_DAYS : NOV_DAYS;
  return date(m, Math.min(d + 1, last));
};
const detractorScore = () => (rand() < 0.8 ? randInt(0, 6) : randInt(7, 8));

const rows = [];

for (const theme of THEMES) {
  const originals = theme.texts.filter((t) => !t.startsWith('='));
  const novCount = Math.round(theme.texts.length * theme.novShare);
  const inNov = shuffle(theme.texts.map((_, i) => i < novCount));
  const built = [];
  theme.texts.forEach((text, i) => {
    if (text.startsWith('=')) {
      const of = built[Number(text.slice(1))];
      if (!of || of.duplicateOf) throw new Error(`${theme.key}: bad duplicate ${text}`);
      const row = { ...of, date: nextDay(of.date), duplicateOf: of };
      built.push(row);
      return;
    }
    const source = pick(theme.sources);
    built.push({
      text,
      label: theme.key,
      source,
      segment: pick(theme.segments),
      nps: source === 'nps' ? detractorScore() : null,
      date: randomDate(inNov[i]),
      duplicateOf: null,
    });
  });
  if (new Set(originals).size !== originals.length) {
    throw new Error(`${theme.key}: repeated text without "=N"`);
  }
  rows.push(...built);
}

for (const text of OTHER) {
  const source = pick({ ticket: 3, nps: 4, review: 3 });
  rows.push({
    text,
    label: 'other',
    source,
    segment: pick({ smb: 4, 'mid-market': 3, enterprise: 3 }),
    nps: source === 'nps' ? randInt(5, 10) : null,
    date: randomDate(rand() < 0.5),
    duplicateOf: null,
  });
}

for (const text of NOISE) {
  // Short answers to the NPS survey's open question are the usual noise.
  const source = pick({ ticket: 1, nps: 7, review: 2 });
  rows.push({
    text,
    label: 'noise',
    source,
    segment: pick({ smb: 4, 'mid-market': 3, enterprise: 3 }),
    nps: source === 'nps' ? randInt(0, 10) : null,
    date: randomDate(rand() < 0.5),
    duplicateOf: null,
  });
}

if (rows.length !== 300) throw new Error(`expected 300 rows, got ${rows.length}`);

// Order by date with a seeded tie-break, so ids do not reveal the theme.
const order = rows.map((row) => ({ row, tie: rand() }));
order.sort((a, b) => a.row.date.localeCompare(b.row.date) || a.tie - b.tie);
order.forEach(({ row }, i) => {
  row.id = `FB-${String(i + 1).padStart(4, '0')}`;
});

const csvCell = (value) => {
  const s = value === null || value === undefined ? '' : String(value);
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};
const csv = (header, lines) =>
  [header, ...lines].map((cells) => cells.map(csvCell).join(',')).join('\n') + '\n';

const sorted = order.map(({ row }) => row);
writeFileSync(
  join(HERE, 'saas_feedback_synthetic.csv'),
  csv(
    ['id', 'date', 'source', 'segment', 'nps_score', 'text'],
    sorted.map((r) => [r.id, r.date, r.source, r.segment, r.nps, r.text]),
  ),
);
writeFileSync(
  join(HERE, 'saas_feedback_labels.csv'),
  csv(
    ['id', 'label', 'duplicate_of'],
    sorted.map((r) => [r.id, r.label, r.duplicateOf ? r.duplicateOf.id : '']),
  ),
);

// Summary for the README.
const summary = {};
for (const r of sorted) {
  const s = (summary[r.label] ??= { total: 0, oct: 0, nov: 0, dup: 0, sources: {}, segments: {} });
  s.total += 1;
  s[r.date.startsWith('2026-11') ? 'nov' : 'oct'] += 1;
  if (r.duplicateOf) s.dup += 1;
  s.sources[r.source] = (s.sources[r.source] ?? 0) + 1;
  s.segments[r.segment] = (s.segments[r.segment] ?? 0) + 1;
}
console.log(JSON.stringify(summary, null, 1));
