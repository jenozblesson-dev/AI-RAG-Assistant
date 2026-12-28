// The page works without this file. With it, a question shows its progress, and one passage is open at a time.
const $ = selector => document.querySelector(selector);
let running = null;

function openPassage(link, focus) {
  document.querySelectorAll('.source').forEach(other => other.setAttribute('aria-expanded', other === link));
  document.querySelectorAll('#panel article').forEach(article => article.hidden = !link || '#' + article.id !== link.hash);
  if ($('#panel')) $('#panel').hidden = !link;
  $('.desk').classList.toggle('open', !!link);
  if (link && focus) $(link.hash).focus({preventScroll: innerWidth > 900});
}

function start() {
  document.querySelectorAll('.source').forEach(link => link.setAttribute('role', 'button'));
  if ($('.source')) openPassage($('.source'), false);
  if ($('.problem')) showReport(false);
  const number = $('#report input[name=number]'), conversation = $('#conversation').value;
  // Only numbers go into the address, never the question. With them, a refresh shows the same answer again
  if (number) history.replaceState(null, '', '/ask?earlier=' + number.value + '&conversation=' + conversation);
}

function showSign(open) {
  openPassage(null);
  $('#sign').hidden = !open;
  $('.desk').classList.toggle('open', open);
  $('#kept').hidden = !$('.asked') && !sessionStorage.again;
  if (open) $('#sign input').focus(); else $('#q').focus();
}

async function watchSignIn() {  // after 30 minutes without activity, nothing of the staff stays on the screen
  const {left} = await fetch('/signed-in').then(got => got.json()).catch(() => ({left: 60}));
  if (left > 0) setTimeout(watchSignIn, left * 1000 + 1000);
  else location.assign('/sign-in?ended=true');
}

function showReport(open) {
  $('#report').hidden = !open;
  $('.problem').setAttribute('aria-expanded', open);
  if (open) {
    $('#report input[type=radio]').focus();
    $('#report').scrollIntoView({block: 'nearest'});
  }
}

async function sendReport(form) {
  const button = form.querySelector('button');
  button.disabled = true;
  try {
    const got = await fetch('/ask/problem', {method: 'POST', body: new URLSearchParams(new FormData(form))});
    if (new URL(got.url).pathname !== '/ask') return location.assign(got.url);  // the person was signed out
    const sent = new DOMParser().parseFromString(await got.text(), 'text/html').querySelector('#report.sent');
    if (!sent) throw new Error('The report was not saved');
    if (!form.isConnected) return;  // another question was asked in the meantime
    $('#report').replaceWith(sent);
    $('.problem').remove();
    sent.focus();
  } catch (error) {
    button.disabled = false;
    if (!form.querySelector('[role=alert]')) button.parentElement.insertAdjacentHTML('beforebegin', '<p class="gap" role="alert">The report was not sent. Please try again.</p>');
  }
}

function working(question) {
  openPassage(null);
  const title = document.createElement('h1');
  title.className = 'asked';
  title.textContent = question;
  if ($('#hello')) $('#hello').remove();
  $('.desk').classList.remove('home');
  $('#examples').hidden = true;
  $('#q').value = '';
  $('#result').innerHTML = '<ol class="steps"></ol><div class="row"><button type="button" class="quiet stop">Stop</button></div>';
  $('#result').prepend(title);
  step('Reading the question');
}

function step(text) {
  const last = $('.steps .now');
  if (!$('.steps') || (last && last.textContent === text)) return;
  if (last && last.textContent.startsWith('Another')) last.remove();
  else if (last && text.startsWith('Another')) last.remove();
  else if (last) last.className = 'done';
  const item = document.createElement('li');
  item.className = 'now';
  item.textContent = text;
  $('.steps').append(item);
}

async function ask(question, documents = '') {
  const run = running = {ticket: crypto.randomUUID(), question};
  working(question);
  const timer = setInterval(async () => {
    const answer = await fetch('/ask/progress/' + run.ticket).then(got => got.json()).catch(() => ({}));
    if (running === run && answer.state) step(answer.state);
  }, 400);
  try {
    const got = await fetch('/ask', {method: 'POST', body: new URLSearchParams({question, ticket: run.ticket, conversation: $('#conversation').value, documents, staff: $('#sign') ? '' : '1'})});
    const page = new DOMParser().parseFromString(await got.text(), 'text/html');
    if (running !== run) return;
    if (!got.url.endsWith('/ask')) {  // the person was signed out
      sessionStorage.again = question;
      return location.assign(got.url);
    }
    ['.desk > nav', '#result', '#examples'].forEach(part => $(part) && $(part).replaceWith(page.querySelector(part)));
    if ($('#panel')) $('#panel').remove();
    if (page.querySelector('#panel')) $('main').after(page.querySelector('#panel'));
    $('#conversation').value = page.querySelector('#conversation').value;
    $('#q').placeholder = page.querySelector('#q').placeholder;
    start();
    $('#q').focus({preventScroll: true});
  } catch (error) {
    if (running === run) $('#result').innerHTML = '<p class="message stop">The assistant is not available. Please tell the Admin.</p>';
  } finally {
    clearInterval(timer);
    if (running === run) running = null;
  }
}

document.addEventListener('submit', event => {
  if (event.target.closest('#report')) {
    event.preventDefault();
    sendReport(event.target);
  }
  if (event.target.closest('#sign') && $('.asked')) sessionStorage.again = $('.asked').textContent;
  if (event.target.id !== 'ask') return;
  event.preventDefault();
  if (!running && $('#q').value.trim()) ask($('#q').value.trim());
});

document.addEventListener('click', event => {
  const source = event.target.closest('.source');
  if (source) {
    event.preventDefault();
    openPassage(source.getAttribute('aria-expanded') === 'true' ? null : source, true);
  } else if (event.target.matches('.close')) {
    const open = $('.source[aria-expanded=true]');
    openPassage(null);
    open.focus();
  } else if (event.target.matches('.problem')) {
    showReport($('#report').hidden);
  } else if (event.target.matches('.cancel')) {
    showReport(false);
    $('.problem').focus();
  } else if (event.target.matches('.example')) {
    if (!running) ask(event.target.textContent);
  } else if (event.target.matches('.instead')) {
    event.preventDefault();
    if (!running) ask($('.asked').textContent, '1');
  } else if (event.target.matches('#sign-open, .sign-here') && $('#sign')) {
    event.preventDefault();
    showSign(true);
  } else if (event.target.matches('#sign-close')) {
    event.preventDefault();
    sessionStorage.removeItem('again');
    showSign(false);
  } else if (event.target.matches('.copy')) {
    const parts = document.querySelectorAll('#result .answer, #result .gap, #result .warn, #result .rule');
    navigator.clipboard.writeText([...parts].map(part => part.innerText).join('\n\n'));
    event.target.textContent = 'Copied';
    setTimeout(() => event.target.textContent = 'Copy answer', 1500);
  } else if (event.target.matches('.stop') && running) {
    const {ticket, question} = running;
    running = null;
    fetch('/ask/stop/' + ticket, {method: 'POST'});
    $('#result').replaceChildren();
    $('#examples').hidden = false;
    $('#q').value = question;
    $('#q').focus();
  }
});

document.addEventListener('keydown', event => {
  if (event.key === ' ' && event.target.matches('.source')) { event.preventDefault(); event.target.click(); }
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.target.id === 'q') { event.preventDefault(); $('#ask').requestSubmit(); }
});

start();
if (!$('#sign')) {
  watchSignIn();
  const again = sessionStorage.again;
  sessionStorage.removeItem('again');
  if (again) ask(again);
} else if (!$('#sign').hidden) showSign(true);
