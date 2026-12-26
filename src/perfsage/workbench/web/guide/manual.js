'use strict';

function addCopyButton(parent, label, value, className) {
  const button = document.createElement('button');
  button.textContent = label;
  button.className = className;
  button.setAttribute('aria-live', 'polite');
  button.addEventListener('click', async () => {
    try {
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(value);
      } else {
        // The intranet deployment also runs on HTTP without the Clipboard API.
        const field = document.createElement('textarea');
        field.value = value;
        button.after(field);
        field.select();
        const copied = document.execCommand('copy');
        field.remove();
        button.focus({preventScroll:true});
        if (!copied) throw new Error('copy unavailable');
      }
      button.textContent = '已复制';
      setTimeout(() => { button.textContent = label; }, 1800);
    } catch {
      window.prompt('请手动复制', value);
    }
  });
  parent.append(button);
}

const offline = location.protocol === 'file:';
if (offline) {
  document.querySelector('header a[href="/"]').replaceWith('离线版');
  for (const link of document.querySelectorAll('a[href^="/help/reference/"]')) {
    link.replaceWith(link.textContent);
  }
}

const directory = document.querySelector('.directory');
const nav = directory.querySelector('nav');
const mobile = matchMedia('(max-width:880px)');
const links = [...nav.querySelectorAll('a')];
const headings = links.map(link => document.getElementById(link.hash.slice(1)));
headings.forEach(heading => {
  const target = new URL(location.href);
  target.search = '';
  target.hash = heading.id;
  addCopyButton(heading, offline ? '复制本机链接' : '复制链接', target.href, 'share');
});
function resetDirectory() {
  directory.open = !mobile.matches;
}
resetDirectory();
mobile.addEventListener('change', resetDirectory);
document.addEventListener('click', event => {
  if (mobile.matches && (!directory.contains(event.target) || event.target.closest('nav a'))) {
    directory.open = false;
  }
});
directory.addEventListener('keydown', event => {
  if (mobile.matches && event.key === 'Escape') {
    directory.open = false;
    directory.querySelector('summary').focus();
  }
});
for (const code of document.querySelectorAll('pre > code')) {
  addCopyButton(code.parentElement, '复制示例', code.textContent.trim(), 'copy');
}
const demos = document.querySelectorAll('video');
for (const demo of demos) {
  // Keep the controls off the screenshot until playback starts.
  const play = document.createElement('button');
  play.textContent = '▶ 播放演示';
  const caption = demo.nextElementSibling;
  caption.querySelector('span').replaceWith(play);
  const english = caption.querySelector('a[hreflang="en"]');
  if (english) {
    const label = document.createElement('label');
    const language = document.createElement('select');
    language.add(new Option('中文', demo.src));
    language.add(new Option('English', english.href));
    label.append('配音', language);
    english.replaceWith(label);
    language.onchange = () => {
      const playing = !demo.paused;
      const time = demo.ended ? 0 : demo.currentTime;
      demo.defaultPlaybackRate = demo.playbackRate;
      demo.src = language.value;
      if (time) {
        demo.preload = 'metadata';
        demo.currentTime = time;
      }
      if (playing) demo.play();
    };
  }
  demo.controls = false;
  play.onclick = () => {
    demo.controls = true;
    if (demo.paused) demo.play();
    else demo.pause();
  };
  demo.addEventListener('click', () => {
    if (!demo.controls) play.click();
  });
  demo.addEventListener('play', () => {
    play.textContent = 'Ⅱ 暂停演示';
    for (const other of demos) if (other !== demo) other.pause();
  });
  demo.addEventListener('pause', () => { play.textContent = '▶ 播放演示'; });
}

function revealCurrent() {
  const current = nav.querySelector('[aria-current]');
  current.parentElement.open = true;
  const item = current.getBoundingClientRect();
  const menu = nav.getBoundingClientRect();
  if (item.top < menu.top || item.bottom > menu.bottom) {
    nav.scrollTop += item.top - menu.top - menu.height / 2;
  }
}
function highlight() {
  // The last sections can share a scroll position on tall screens.
  const atEnd = Math.ceil(window.scrollY + window.innerHeight) >= document.documentElement.scrollHeight;
  const index = atEnd
    ? headings.findIndex(h => h.matches(':target') && h.getBoundingClientRect().top >= 0)
    : headings.findLastIndex(h => h.getBoundingClientRect().top <= 150);
  const current = links[index] ?? (atEnd ? links.at(-1) : links[0]);
  if (current.hasAttribute('aria-current')) return;
  document.querySelector('nav [aria-current]')?.removeAttribute('aria-current');
  current.setAttribute('aria-current', 'location');
  directory.querySelector('summary span').textContent = current.textContent;
  if (directory.open) revealCurrent();
}
directory.addEventListener('toggle', () => {
  if (directory.open) revealCurrent();
});
window.addEventListener('scroll', highlight, {passive:true});
window.addEventListener('hashchange', highlight);
window.addEventListener('resize', highlight);
highlight();
