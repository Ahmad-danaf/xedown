/* The only script permitted to run in the preview. */
(function () {
  "use strict";

  var CONTENT_ID = "xedown-content";

  var DEFAULT_CONFIG = {
    codeCopy: true,
    imageFallback: "placeholder",
    purpose: "preview",
    dark: false
  };
  var MAX_COPY_CHARS = 1048576;
  var COPY_ANSWER_MS = 1500;
  var COPY_REVERT_MS = 1500;

  /* The exact text the author wrote, captured before highlight() rewrites
     the block. Keyed by the <code> element and thrown away with it. */
  var sources = new WeakMap();
  var pendingCopies = {};
  var nextCopyToken = 0;

  var config = readConfig();
  var mermaidRenderSeq = 0;
  var mermaidPending = 0;
  /* Finished drawings by source, from the last pass only. */
  var mermaidDrawn = new Map();
  /* The last place the page was put while diagrams were still drawing. */
  var heldPlace = null;

  function readConfig() {
    var merged = {
      codeCopy: DEFAULT_CONFIG.codeCopy,
      imageFallback: DEFAULT_CONFIG.imageFallback,
      purpose: DEFAULT_CONFIG.purpose,
      dark: DEFAULT_CONFIG.dark
    };
    try {
      var supplied = window.xedownConfig || {};
      if (typeof supplied.codeCopy === "boolean") { merged.codeCopy = supplied.codeCopy; }
      if (typeof supplied.imageFallback === "string") {
        merged.imageFallback = supplied.imageFallback;
      }
      if (supplied.purpose === "print" || supplied.purpose === "export") {
        merged.purpose = supplied.purpose;
      }
      if (typeof supplied.dark === "boolean") { merged.dark = supplied.dark; }
    } catch (e) {
      /* A page rendered without a config block still works. */
    }
    return merged;
  }

  /* The host's route to a page that is already loaded: a settings change
     must not need a reload to be seen. */
  function setConfig(partial) {
    if (!partial) { return; }
    if (typeof partial.codeCopy === "boolean") { config.codeCopy = partial.codeCopy; }
    if (typeof partial.imageFallback === "string") {
      config.imageFallback = partial.imageFallback;
    }
    applyCodeCopy(content() || document.body);
    /* The copy button decides whether a block needs room above its code. */
    refreshCodeBlocks();
  }

  function content() {
    return document.getElementById(CONTENT_ID);
  }

  function post(payload) {
    try {
      if (window.webkit && window.webkit.messageHandlers &&
          window.webkit.messageHandlers.xedown) {
        window.webkit.messageHandlers.xedown.postMessage(JSON.stringify(payload));
      }
    } catch (e) {
      /* The host is absent (for example when previewing the page directly). */
    }
  }

  function prefersReducedMotion() {
    try {
      return typeof window.matchMedia === "function" &&
        window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    } catch (e) {
      return false;
    }
  }

  function blockLanguage(block) {
    var classes = (block.className || "").split(/\s+/);
    for (var c = 0; c < classes.length; c++) {
      if (classes[c].indexOf("language-") === 0) {
        return classes[c].slice("language-".length);
      }
    }
    return null;
  }

  function isMermaidBlock(block) {
    return blockLanguage(block) === "mermaid";
  }

  function highlight(root) {
    if (typeof hljs === "undefined") { return; }
    var engine = hljs.default || hljs;
    var blocks = root.querySelectorAll("pre > code");
    for (var i = 0; i < blocks.length; i++) {
      var block = blocks[i];
      var declared = blockLanguage(block);
      /* Mermaid is rendered as a diagram, not syntax-highlighted as code. */
      if (declared === "mermaid") { continue; }
      /* No language, or one outside the bundle, renders as a plain block.
         The bundle throws on unregistered languages, so guard both ways. */
      if (!declared || !engine.getLanguage(declared)) { continue; }
      try {
        var result = engine.highlight(block.textContent, { language: declared });
        block.innerHTML = result.value;
        block.classList.add("hljs");
      } catch (e) {
        /* Leave the block unhighlighted rather than breaking the document. */
      }
    }
  }

  function captureSources(root) {
    var blocks = root.querySelectorAll("pre > code");
    for (var i = 0; i < blocks.length; i++) {
      var text = blocks[i].textContent || "";
      /* The newline before a closing fence is a delimiter, not code. */
      if (text.charAt(text.length - 1) === "\n") { text = text.slice(0, -1); }
      /* textContent can never contain "\r": the text reaching the renderer
         already came from a GtkTextBuffer, which holds "\n" regardless of
         the file's line endings and restores the original ending on save,
         and Python-Markdown strips any carriage return that survives that
         while building the HTML, so none ever reaches the page. So this
         always matches what selecting and copying in the source view would
         return -- there is no CRLF to preserve at this layer. */
      sources.set(blocks[i], text);
    }
  }

  /* The button is a sibling of <pre>, never a child: <pre> scrolls
     horizontally, and a child would slide out of view on a long line. */
  function wrapCodeBlocks(root) {
    var blocks = root.querySelectorAll("pre > code");
    for (var i = 0; i < blocks.length; i++) {
      var block = blocks[i];
      if (isMermaidBlock(block)) { continue; }
      var pre = block.parentNode;
      if (!pre || !pre.parentNode) { continue; }
      if (pre.parentNode.className === "xedown-code-block") { continue; }
      var wrapper = document.createElement("div");
      wrapper.className = "xedown-code-block";
      pre.parentNode.insertBefore(wrapper, pre);
      wrapper.appendChild(pre);
    }
  }

  function applyCodeCopy(root) {
    var wrappers = root.querySelectorAll(".xedown-code-block");
    for (var i = 0; i < wrappers.length; i++) {
      var existing = wrappers[i].querySelector(".xedown-copy");
      if (!config.codeCopy) {
        /* Removed, not hidden: nothing left to focus, find or copy. */
        if (existing) { existing.parentNode.removeChild(existing); }
      } else if (!existing) {
        wrappers[i].appendChild(makeCopyButton());
      }
    }
  }

  function makeCopyButton() {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "xedown-copy";
    setCopyLabel(button, "Copy");
    button.addEventListener("click", function () { requestCopy(button); });
    return button;
  }

  function setCopyLabel(button, label) {
    button.textContent = label;
    button.setAttribute("aria-label", label === "Copy" ? "Copy code" : label);
  }

  function requestCopy(button) {
    var wrapper = button.parentNode;
    var block = wrapper ? wrapper.querySelector("pre > code") : null;
    var text = block ? sources.get(block) : null;
    if (typeof text !== "string" || text.length > MAX_COPY_CHARS) {
      finishCopy(button, false);
      return;
    }
    nextCopyToken += 1;
    var token = nextCopyToken;
    pendingCopies[token] = button;
    post({ type: "copy", token: token, text: text });
    /* post() silently does nothing when the host is absent -- which is the
       case for a page opened straight in a browser -- so an unanswered
       click has to resolve by itself rather than sit on "Copy" forever. */
    window.setTimeout(function () {
      if (pendingCopies[token]) { copyResult(token, false); }
    }, COPY_ANSWER_MS);
  }

  function copyResult(token, ok) {
    var button = pendingCopies[token];
    if (!button) { return; }
    delete pendingCopies[token];
    finishCopy(button, ok);
  }

  function finishCopy(button, ok) {
    setCopyLabel(button, ok ? "Copied" : "Copy failed");
    window.setTimeout(function () { setCopyLabel(button, "Copy"); }, COPY_REVERT_MS);
  }

  /* --- long lines in code blocks ------------------------------------------

     A block whose longest line does not fit gets a fade over each cut-off
     edge and a footer saying how much is hidden, with a "Wrap lines" action.
     A block that fits is never touched. preview.css draws all of it from the
     classes set here. */

  var HINT_CLASS = "xedown-code-hint";

  /* Which blocks the reader wrapped, by position among the page's code
     blocks. A body swap (every debounced edit) rebuilds every block, and
     this is what puts the reader's choice back on it. A full page load
     starts a fresh script, and so starts unwrapped. */
  var wrappedBlocks = {};

  /* A wrapped block's own highlighted markup, restored on unwrap. Keyed by
     the <code> element and thrown away with it, like `sources`. */
  var unwrappedHtml = new WeakMap();

  /* One observer for every <pre>, emptied on each decorate(): the blocks it
     watched were replaced along with the body. */
  var codeObserver = typeof ResizeObserver === "function"
    ? new ResizeObserver(function (entries) {
      var wrappers = [];
      for (var i = 0; i < entries.length; i++) {
        var pre = entries[i].target;
        var width = entries[i].contentRect.width;
        /* Observing reports every block once straight away, at the width
           decorate() has just measured: only a real change is worth a
           second pass over the page. */
        if (observedWidths.get(pre) === width) { continue; }
        observedWidths.set(pre, width);
        if (pre.parentNode) { wrappers.push(pre.parentNode); }
      }
      if (wrappers.length) { refreshWrappers(wrappers); }
    })
    : null;

  var measureContext = null;
  /* Column width by font, so a page of blocks in one font measures once. */
  var columnWidths = {};
  /* Each <pre>'s width when last measured, so the observer can tell a resize
     from its own first report. */
  var observedWidths = new WeakMap();

  /* One column of the code font, in CSS pixels. Measured off-DOM on a
     canvas, so asking never changes the layout it is asking about. */
  function columnWidth(code) {
    try {
      var style = window.getComputedStyle(code);
      var font = style.fontStyle + " " + style.fontWeight + " " +
        style.fontSize + " " + style.fontFamily;
      if (!columnWidths[font]) {
        if (!measureContext) {
          measureContext = document.createElement("canvas").getContext("2d");
        }
        measureContext.font = font;
        columnWidths[font] = measureContext.measureText("0000000000").width / 10;
      }
      return columnWidths[font] > 0 ? columnWidths[font] : null;
    } catch (e) {
      return null;
    }
  }

  function tabSize(element) {
    var size = parseInt(window.getComputedStyle(element).tabSize, 10);
    return size > 0 ? size : 8;
  }

  /* Columns a line occupies, with each tab advancing to its next stop. */
  function columnsOf(line, tab) {
    var columns = 0;
    for (var i = 0; i < line.length; i++) {
      columns = line.charAt(i) === "\t" ? (Math.floor(columns / tab) + 1) * tab : columns + 1;
    }
    return columns;
  }

  function longestLine(code) {
    var text = sources.get(code);
    if (typeof text !== "string") { text = code.textContent || ""; }
    /* tab-size is only worth a style lookup when there is a tab to size. */
    var tab = text.indexOf("\t") >= 0 ? tabSize(code) : 8;
    var lines = text.split("\n");
    var longest = 0;
    for (var i = 0; i < lines.length; i++) {
      longest = Math.max(longest, columnsOf(lines[i], tab));
    }
    return longest;
  }

  function hiddenCharacters(pre, code, preStyle) {
    var width = columnWidth(code);
    if (!width) { return 0; }
    var room = pre.clientWidth - parseFloat(preStyle.paddingLeft) -
      parseFloat(preStyle.paddingRight);
    var visible = Math.floor(room / width);
    return Math.max(1, longestLine(code) - visible);
  }

  function makeHint(wrapper) {
    var hint = document.createElement("div");
    hint.className = HINT_CLASS;
    hint.hidden = true;
    var text = document.createElement("span");
    text.className = "xedown-code-hint-text";
    var separator = document.createElement("span");
    separator.className = "xedown-code-hint-sep";
    separator.setAttribute("aria-hidden", "true");
    separator.textContent = "·";
    var button = document.createElement("button");
    button.type = "button";
    button.className = "xedown-code-wrap";
    button.addEventListener("click", function () {
      setBlockWrapped(wrapper, !wrapper.classList.contains("xedown-wrapped"), true);
    });
    hint.appendChild(text);
    hint.appendChild(separator);
    hint.appendChild(button);
    wrapper.appendChild(hint);
    return hint;
  }

  /* Which sides have more to show, from the live scroll position. */
  function fadesOf(pre, overflowing) {
    var limit = pre.scrollWidth - pre.clientWidth;
    var travelled = Math.abs(pre.scrollLeft);
    return {
      left: overflowing && travelled > 1,
      right: overflowing && travelled < limit - 1
    };
  }

  function applyFades(wrapper, fades) {
    toggleClass(wrapper, "xedown-more-left", fades.left);
    toggleClass(wrapper, "xedown-more-right", fades.right);
  }

  /* The fades only: called on every scroll, so it reads positions and
     nothing else. */
  function updateCodeFades(wrapper) {
    var pre = wrapper.querySelector("pre");
    if (!pre) { return; }
    applyFades(wrapper, fadesOf(pre, wrapper.classList.contains("xedown-overflowing")));
  }

  /* The first colour behind <pre> that is not transparent: the block's own
     surface in most themes, the page itself in one (`minimal`) that draws
     code on the page background. The fade has to be exactly this, or it
     shows as a band rather than as text fading out. */
  function surfaceBehind(element) {
    for (var node = element; node && node.nodeType === 1; node = node.parentNode) {
      var colour = window.getComputedStyle(node).backgroundColor;
      if (colour && colour !== "transparent" && !/^rgba\(.*,\s*0\)$/.test(colour)) {
        return colour;
      }
    }
    return "";
  }

  /* Everything a block's cue depends on, read in one go. Kept apart from
     `applyCodeMeasure`, which only writes, so refreshing every block on a
     page lays it out once rather than once per block. */
  /* The copy button sits over the block's top corner, out of flow. Where the
     first line of code reaches under it -- a long line, a cut-off or
     wrapped block, or any first line at all in a right-to-left document,
     where the button is on the left with the code -- the block is given
     room above its code instead, so the button never covers text. Every
     other block keeps its spacing. Read from the laid-out button, so it
     follows the theme, the text size and the zoom. */
  function copyCoversCode(wrapper, pre, code, overflowing, wrapped) {
    var copy = wrapper.querySelector(".xedown-copy");
    if (!copy) { return false; }
    if (overflowing || wrapped) { return true; }
    var text = sources.get(code);
    if (typeof text !== "string") { text = code.textContent || ""; }
    var end = text.indexOf("\n");
    var first = end >= 0 ? text.slice(0, end) : text;
    if (!/\S/.test(first)) { return false; }
    var width = columnWidth(code);
    if (!width) { return true; }
    var preStyle = window.getComputedStyle(pre);
    var box = pre.getBoundingClientRect();
    var button = copy.getBoundingClientRect();
    var gap = width;
    var textLeft = box.left + pre.clientLeft + parseFloat(preStyle.paddingLeft);
    var tab = first.indexOf("\t") >= 0 ? tabSize(code) : 8;
    var textRight = textLeft + columnsOf(first, tab) * width;
    return textRight > button.left - gap && textLeft < button.right + gap;
  }

  function measureCodeBlock(wrapper) {
    var pre = wrapper.querySelector("pre");
    var code = pre ? pre.querySelector("code") : null;
    if (!code) { return null; }
    var wrapped = wrapper.classList.contains("xedown-wrapped");
    var overflowing = !wrapped && pre.scrollWidth - pre.clientWidth > 1;
    observedWidths.set(pre, pre.clientWidth - 0);
    var copyRoom = copyCoversCode(wrapper, pre, code, overflowing, wrapped);
    if (!overflowing) {
      /* The common case, and the cheap one: nothing to draw, nothing to
         measure. */
      return {
        wrapper: wrapper, wrapped: wrapped, overflowing: false,
        fades: { left: false, right: false }, copyRoom: copyRoom
      };
    }
    var preStyle = window.getComputedStyle(pre);
    return {
      wrapper: wrapper,
      wrapped: wrapped,
      copyRoom: copyRoom,
      overflowing: true,
      fades: fadesOf(pre, true),
      hidden: hiddenCharacters(pre, code, preStyle),
      radius: preStyle.borderTopRightRadius || "0px",
      /* A classic (non-overlay) scrollbar takes room at <pre>'s bottom;
         the footer and the fades sit above it rather than on it. */
      scrollbar: Math.max(0, pre.offsetHeight - pre.clientHeight -
        pre.clientTop - parseFloat(preStyle.borderBottomWidth || "0")) + "px",
      surface: surfaceBehind(pre)
    };
  }

  function applyCodeMeasure(m) {
    var wrapper = m.wrapper;
    toggleClass(wrapper, "xedown-overflowing", m.overflowing);
    toggleClass(wrapper, "xedown-copy-room", !!m.copyRoom);
    applyFades(wrapper, m.fades);
    if (m.radius) { wrapper.style.setProperty("--xedown-code-radius", m.radius); }
    if (m.scrollbar) { wrapper.style.setProperty("--xedown-code-scrollbar", m.scrollbar); }
    if (m.surface) { wrapper.style.setProperty("--xedown-code-fade", m.surface); }

    var hint = wrapper.querySelector("." + HINT_CLASS);
    if (m.overflowing || m.wrapped) {
      if (!hint) { hint = makeHint(wrapper); }
      var text = hint.querySelector(".xedown-code-hint-text");
      var button = hint.querySelector(".xedown-code-wrap");
      /* The label carries the state ("Wrap" or "Unwrap"); an aria-pressed
         on top would have a screen reader say it twice. */
      if (m.wrapped) {
        text.textContent = "Wrapped";
        button.textContent = "Unwrap";
        button.setAttribute("aria-label", "Unwrap long lines");
      } else {
        text.textContent = "\u2194 " + m.hidden +
          (m.hidden === 1 ? " more character" : " more characters");
        button.textContent = "Wrap lines";
        button.setAttribute("aria-label", "Wrap long lines");
      }
      hint.hidden = false;
    } else if (hint) {
      hint.hidden = true;
    }
  }

  function refreshCodeBlock(wrapper) {
    var m = measureCodeBlock(wrapper);
    if (!m) { return; }
    applyCodeMeasure(m);
  }

  function refreshWrappers(wrappers) {
    var measured = [];
    var i;
    for (i = 0; i < wrappers.length; i++) {
      var m = measureCodeBlock(wrappers[i]);
      if (m) { measured.push(m); }
    }
    /* Writes only from here on: no layout is read back until the browser's
       own next one. */
    for (i = 0; i < measured.length; i++) { applyCodeMeasure(measured[i]); }
  }

  function refreshCodeBlocks() {
    var root = content() || document.body;
    refreshWrappers(root.querySelectorAll(".xedown-code-block"));
  }

  /* One block element per source line, so each line can hang its own
     continuation. Highlighting spans that run across a newline (a multi-line
     string or comment) are closed at the end of one line and re-opened, as
     shallow clones, at the start of the next, so every line keeps its
     colour. Each line keeps its "\n", so textContent and a selection read
     exactly as before. */
  function splitLines(code) {
    var lines = [];
    var line = null;
    var open = []; /* [{source, clone}] from outermost to innermost */

    function startLine() {
      line = document.createElement("span");
      line.className = "xedown-line";
      lines.push(line);
      var parent = line;
      for (var i = 0; i < open.length; i++) {
        var clone = open[i].source.cloneNode(false);
        parent.appendChild(clone);
        open[i].clone = clone;
        parent = clone;
      }
    }

    function current() {
      return open.length ? open[open.length - 1].clone : line;
    }

    function walk(node) {
      var children = Array.prototype.slice.call(node.childNodes);
      for (var i = 0; i < children.length; i++) {
        var child = children[i];
        if (child.nodeType === 3) {
          var parts = (child.nodeValue || "").split("\n");
          for (var p = 0; p < parts.length; p++) {
            if (p > 0) {
              current().appendChild(document.createTextNode("\n"));
              startLine();
            }
            if (parts[p]) { current().appendChild(document.createTextNode(parts[p])); }
          }
        } else if (child.nodeType === 1) {
          var shallow = child.cloneNode(false);
          current().appendChild(shallow);
          open.push({ source: child, clone: shallow });
          walk(child);
          open.pop();
        }
      }
    }

    startLine();
    walk(code);
    /* The newline before the closing fence leaves an empty last line. */
    if (lines.length > 1 && !lines[lines.length - 1].textContent) { lines.pop(); }

    while (code.firstChild) { code.removeChild(code.firstChild); }
    for (var n = 0; n < lines.length; n++) { code.appendChild(lines[n]); }
    hangLines(code);
  }

  /* Each line's continuation hangs two columns past its own indentation,
     counted at the code's current tab-size -- so a tab width that moves
     re-hangs the lines in place rather than re-splitting them, which would
     drop any search marks inside. */
  function hangLines(code) {
    var tab = tabSize(code);
    for (var line = code.firstElementChild; line; line = line.nextElementSibling) {
      var leading = /^[ \t]*/.exec(line.textContent)[0];
      var hang = columnsOf(leading, tab) + 2;
      /* CSSOM, not a style attribute: the page's CSP refuses the second. */
      line.style.setProperty("padding-inline-start", hang + "ch");
      line.style.setProperty("text-indent", "-" + hang + "ch");
    }
  }

  function blockIndex(wrapper) {
    var root = content() || document.body;
    return Array.prototype.indexOf.call(
      root.querySelectorAll(".xedown-code-block"), wrapper
    );
  }

  /* `byReader` is a click: it records the choice and keeps any live search
     marked. A replay from `wrappedBlocks` during decorate() needs neither --
     the body swap re-runs the search after it. */
  function setBlockWrapped(wrapper, on, byReader) {
    var code = wrapper.querySelector("pre > code");
    if (!code || on === wrapper.classList.contains("xedown-wrapped")) { return; }
    var search = byReader ? activeSearch : null;
    /* Marks are elements inside the code; the swap below would copy or drop
       them, so they come out first and are put back after. */
    if (search) { clearSearch(); }
    if (on) {
      unwrappedHtml.set(code, code.innerHTML);
      splitLines(code);
    } else if (unwrappedHtml.has(code)) {
      code.innerHTML = unwrappedHtml.get(code);
      unwrappedHtml.delete(code);
    }
    toggleClass(wrapper, "xedown-wrapped", on);
    if (byReader) {
      var index = blockIndex(wrapper);
      if (index >= 0) {
        if (on) { wrappedBlocks[index] = true; } else { delete wrappedBlocks[index]; }
      }
      /* The page forgets on a full reload -- which is what switching back to
         Preview after editing in Markdown mode is -- so the host keeps the
         list and hands it back through setWrapped(). */
      post({ type: "wrap", blocks: wrappedIndexes() });
    }
    refreshCodeBlock(wrapper);
    if (search) { runSearch(search.query, search.caseSensitive, search.token); }
  }

  function wrappedIndexes() {
    var list = [];
    for (var key in wrappedBlocks) {
      if (Object.prototype.hasOwnProperty.call(wrappedBlocks, key)) { list.push(Number(key)); }
    }
    return list;
  }

  /* The host's copy of the reader's choices, after a full page load. */
  function setWrapped(indexes) {
    wrappedBlocks = {};
    if (Object.prototype.toString.call(indexes) === "[object Array]") {
      for (var i = 0; i < indexes.length; i++) {
        var n = Number(indexes[i]);
        if (n >= 0 && n === Math.floor(n)) { wrappedBlocks[n] = true; }
      }
    }
    var root = content() || document.body;
    var wrappers = root.querySelectorAll(".xedown-code-block");
    for (var w = 0; w < wrappers.length; w++) {
      setBlockWrapped(wrappers[w], !!wrappedBlocks[w], false);
    }
  }

  function watchCodeBlocks(root) {
    if (codeObserver) { codeObserver.disconnect(); }
    var wrappers = root.querySelectorAll(".xedown-code-block");
    for (var i = 0; i < wrappers.length; i++) {
      var wrapper = wrappers[i];
      var pre = wrapper.querySelector("pre");
      if (!pre) { continue; }
      if (!pre.xedownWatched) {
        pre.xedownWatched = true;
        pre.addEventListener("scroll", (function (w) {
          return function () { updateCodeFades(w); };
        })(wrapper));
      }
      if (codeObserver) { codeObserver.observe(pre); }
      if (wrappedBlocks[i]) { setBlockWrapped(wrapper, true, false); }
    }
    refreshWrappers(wrappers);
  }

  /* A remote image can legitimately reach the DOM now: the renderer emits one
     whenever the document is permitted to fetch, marked with the
     `xedown-remote` class -- never inferred from the src string, which would
     mean naming our own private scheme here and leaking it into every page
     regardless of whether fetching was ever permitted (the CSP omits the
     scheme entirely when it was not). What this handler cannot do is tell the
     reader WHY a fetch failed -- only Python knows that -- so the generic
     sentence here is replaced by setImageMessage once the host answers the
     imageError we post below. */
  function isFetchedRemoteImage(image) {
    return !!(image && image.classList && image.classList.contains("xedown-remote"));
  }

  function brokenImageMessage(image, src) {
    if (isFetchedRemoteImage(image)) {
      /* This image WAS offered for fetching, so "not fetched" would be
         wrong, and its `src` is xedown's own private scheme URI -- an
         internal detail, not the address the document named, and nothing a
         reader can act on. Kept deliberately short: the host replaces it
         through setImageMessage with the real reason, and this is only what
         shows in the moment before that answer arrives, or if it never
         does. */
      return "Remote image could not be loaded";
    }
    /* A bare web address reaching the DOM some other way: here the src IS
       the address the document named, and worth naming back. */
    if (/^https?:\/\//i.test(src)) { return "Remote image, not fetched: " + src; }
    /* The renderer already replaced anything it could see was missing, so
       reaching here means the file was there at render time: it vanished
       since, or it is not a decodable image. Either way it could not be
       read. */
    return "Image could not be read: " + src;
  }

  function setImageMessage(src, text) {
    var spans = document.querySelectorAll(".xedown-image-error");
    for (var i = 0; i < spans.length; i++) {
      if (spans[i].getAttribute("data-xedown-src") === src) {
        spans[i].textContent = text;
      }
    }
  }

  function brokenImageReplacement(image, source, alt) {
    if (config.imageFallback === "hidden") { return null; }
    var span = document.createElement("span");
    if (config.imageFallback === "alt") {
      if (!alt) { return null; }
      span.className = "xedown-image-alt";
      span.textContent = alt;
      return span;
    }
    span.className = "xedown-image-error";
    span.setAttribute("data-xedown-src", source);
    span.textContent = brokenImageMessage(image, source) +
      (alt ? " — “" + alt + "”" : "");
    return span;
  }

  function markBrokenImage(image) {
    if (!image.parentNode) { return; }
    var source = image.getAttribute("src") || "(no source)";
    var replacement = brokenImageReplacement(image, source, image.getAttribute("alt") || "");
    if (replacement === null) {
      image.parentNode.removeChild(image);
    } else {
      image.parentNode.replaceChild(replacement, image);
    }
    post({ type: "imageError", src: source });
  }

  function watchImages(root) {
    var images = root.querySelectorAll("img");
    for (var i = 0; i < images.length; i++) {
      (function (image) {
        image.addEventListener("error", function () { markBrokenImage(image); });
        image.addEventListener("load", function () {
          image.classList.remove("xedown-loading");
        });
        /* Marked by class, never by id: `class` is prefix-filtered by the
           sanitizer so document content can never claim "xedown-remote", but
           `id` is an unfiltered global attribute and a hostile document could
           write one. Keying the loading state off the class is what keeps an
           ordinary local image with a mischievous id from ever entering it. */
        if (image.classList.contains("xedown-remote") && !image.complete) {
          image.classList.add("xedown-loading");
        }
        if (image.complete && image.naturalWidth === 0) { markBrokenImage(image); }
      })(images[i]);
    }
  }

  function toggleClass(element, name, on) {
    if (on) { element.classList.add(name); } else { element.classList.remove(name); }
  }

  /* Each side is cued only while that side has more to show, read from the
     live scroll position rather than assumed from the width. Mid-scroll both
     sides have more, so both classes are set at once -- preview.css's
     combined ".xedown-more-left.xedown-more-right" selector is what paints
     that state. The 1px slack absorbs sub-pixel layout, which would
     otherwise leave a shadow showing at a hard stop.

     The class names are physical because the shadow is. Which physical side
     has more content is not: in a right-to-left container the resting
     position is 0 with the content overflowing to the LEFT, and scrollLeft
     runs negative from there. So the distance travelled is the magnitude,
     and the container's own direction decides which side that uncovers. */
  function isRightToLeft(element) {
    try {
      return window.getComputedStyle(element).direction === "rtl";
    } catch (e) {
      return false;
    }
  }

  function updateTableCue(wrapper) {
    var limit = wrapper.scrollWidth - wrapper.clientWidth;
    var travelled = Math.abs(wrapper.scrollLeft);
    var rtl = isRightToLeft(wrapper);
    var moreBehind = travelled > 1;
    var moreAhead = travelled < limit - 1;
    toggleClass(wrapper, "xedown-more-left", rtl ? moreAhead : moreBehind);
    toggleClass(wrapper, "xedown-more-right", rtl ? moreBehind : moreAhead);
  }

  function watchTable(wrapper) {
    wrapper.addEventListener("scroll", function () { updateTableCue(wrapper); });
    /* The window can be resized until a table that fitted no longer does. */
    if (typeof ResizeObserver === "function") {
      new ResizeObserver(function () { updateTableCue(wrapper); }).observe(wrapper);
    }
    updateTableCue(wrapper);
  }

  function wrapWideTables(root) {
    var tables = root.querySelectorAll("table");
    for (var i = 0; i < tables.length; i++) {
      var table = tables[i];
      if (table.parentNode &&
          table.parentNode.className === "xedown-table-scroll") { continue; }
      var wrapper = document.createElement("div");
      wrapper.className = "xedown-table-scroll";
      table.parentNode.insertBefore(wrapper, table);
      wrapper.appendChild(table);
      watchTable(wrapper);
    }
  }

  /* --- search ------------------------------------------------------------

     Three entry points that decide nothing: the host asks for a query to be
     marked, for a match to become the current one, or for everything to be
     put back. Which match is current, how many there are and what the label
     says all live in search.py, on the other side of the message channel. */

  var MATCH_CAP = 2000;
  var MARK_CLASS = "xedown-match";
  var CURRENT_CLASS = "xedown-match-current";

  /* Every inline element the sanitizer allows, plus our own <mark>. Anything
     else is a block, and a match never crosses one: the reader sees two
     blocks, not one line. Tag names as the DOM reports them: uppercase. */
  var INLINE_TAGS = {
    A: 1, BDI: 1, CODE: 1, DEL: 1, EM: 1, IMG: 1, INPUT: 1, MARK: 1,
    S: 1, SPAN: 1, STRONG: 1, SUB: 1, SUP: 1
  };

  /* The query the host last asked for, so a body swap can re-apply it. */
  var activeSearch = null;

  function blockOf(node) {
    var element = node.parentNode;
    while (element && element.nodeType === 1 && INLINE_TAGS[element.tagName]) {
      element = element.parentNode;
    }
    return element;
  }

  function isSpace(character) {
    return character === " " || character === "\t" || character === "\n" ||
      character === "\r" || character === "\f";
  }

  /* The rendered text as the reader sees it, plus one {node, offset} entry
     per character so a match position can be turned back into a DOM range.
     A collapsed space's entry also carries `end`: the extent, within that
     same node, of the whitespace run it stands for -- so a match landing on
     one collapsed space still highlights the whole run behind it, not just
     the single character the map entry was built from.

     Whitespace is collapsed because HTML collapses it: Python-Markdown keeps
     the newline from a paragraph the author wrapped over two source lines,
     and searching for the phrase has to find it. The collapse spans nodes, so
     the space between <em>a</em> and <em>b</em> survives. A "\n" is emitted
     at every block boundary and at every <br>; the search entry is
     single-line, so no query can contain one and no match can cross one. */
  function collectText(root) {
    var walker = document.createTreeWalker(
      root,
      NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT,
      {
        acceptNode: function (node) {
          if (node.nodeType === 1 && node.className &&
              (String(node.className).indexOf("xedown-copy") !== -1 ||
               String(node.className).indexOf(HINT_CLASS) !== -1)) {
            return NodeFilter.FILTER_REJECT;
          }
          /* A drawing carries its own stylesheet, and its labels cannot hold
             a <mark>. Its source, just below it, is what gets searched. */
          if (node.nodeType === 1 && node.className === "xedown-mermaid-render") {
            return NodeFilter.FILTER_REJECT;
          }
          return NodeFilter.FILTER_ACCEPT;
        }
      },
      false
    );
    var text = "";
    var map = [];
    var lastBlock = null;
    var pending = null;
    var node;
    while ((node = walker.nextNode())) {
      if (node.nodeType === 1) {
        if (node.tagName === "BR") { text += "\n"; map.push(null); pending = null; }
        continue;
      }
      var block = blockOf(node);
      if (lastBlock !== null && block !== lastBlock) {
        text += "\n";
        map.push(null);
        pending = null;
      }
      lastBlock = block;
      var raw = node.nodeValue || "";
      for (var i = 0; i < raw.length; i++) {
        var character = raw.charAt(i);
        if (isSpace(character)) {
          if (!pending) {
            pending = { node: node, offset: i, end: i + 1 };
          } else if (pending.node === node) {
            pending.end = i + 1;
          }
          continue;
        }
        if (pending) { text += " "; map.push(pending); pending = null; }
        text += character;
        map.push({ node: node, offset: i });
      }
    }
    return { text: text, map: map };
  }

  /* One entry per text node the match covers: a match crossing <strong>
     produces two, which is why the match number is an attribute rather than a
     position in a node list. */
  function collectGroups(map, start, end, index, into) {
    for (var i = start; i < end; i++) {
      var entry = map[i];
      if (!entry) { continue; }
      var last = into.length ? into[into.length - 1] : null;
      if (last && last.node === entry.node && last.index === index) {
        last.end = entry.end || entry.offset + 1;
      } else {
        into.push({
          node: entry.node,
          start: entry.offset,
          end: entry.end || entry.offset + 1,
          index: index
        });
      }
    }
  }

  /* Applied in reverse document order by the caller: splitText invalidates
     every offset after the split, and taking the last one first means no
     offset is ever used after it has moved. */
  function wrapGroup(group) {
    var node = group.node;
    if (!node.parentNode) { return; }
    var target = group.start > 0 ? node.splitText(group.start) : node;
    var length = group.end - group.start;
    if (length < (target.nodeValue || "").length) { target.splitText(length); }
    var mark = document.createElement("mark");
    mark.className = MARK_CLASS;
    mark.setAttribute("data-xedown-match", String(group.index));
    target.parentNode.replaceChild(mark, target);
    mark.appendChild(target);
  }

  /* Lowercasing the whole string would desync `map`: U+0130 is the one
     character whose UTF-16 length changes under toLowerCase, so every
     position after one would shift. Folding per character and keeping any
     character whose lowercase is not a single unit keeps the haystack the
     same length as the map -- the case-insensitive comparison loses that one
     character, which is the right trade against marking the wrong text. */
  function fold(text) {
    var out = "";
    for (var i = 0; i < text.length; i++) {
      var lower = text.charAt(i).toLowerCase();
      out += lower.length === 1 ? lower : text.charAt(i);
    }
    return out;
  }

  function runSearch(query, caseSensitive, token) {
    clearSearch();
    var count = 0;
    var capped = false;
    var root = content();
    if (root && query) {
      var collected = collectText(root);
      var haystack = caseSensitive ? collected.text : fold(collected.text);
      var needle = caseSensitive ? query : fold(query);
      var groups = [];
      var from = 0;
      while (needle) {
        var at = haystack.indexOf(needle, from);
        if (at < 0) { break; }
        if (count >= MATCH_CAP) { capped = true; break; }
        collectGroups(collected.map, at, at + needle.length, count, groups);
        count += 1;
        from = at + needle.length;
      }
      for (var i = groups.length - 1; i >= 0; i--) { wrapGroup(groups[i]); }
      activeSearch = { query: query, caseSensitive: caseSensitive, token: token };
    }
    post({ type: "search", count: count, capped: capped, token: token });
  }

  function setSearchIndex(index) {
    var root = content();
    if (!root) { return; }
    var wanted = String(index);
    var marks = root.querySelectorAll("mark." + MARK_CLASS);
    var first = null;
    for (var i = 0; i < marks.length; i++) {
      var mine = marks[i].getAttribute("data-xedown-match") === wanted;
      toggleClass(marks[i], CURRENT_CLASS, mine);
      if (mine && first === null) { first = marks[i]; }
    }
    var folded = first ? first.closest("details.xedown-mermaid-source") : null;
    if (folded) { folded.open = true; }
    /* Never smooth: this runs on every keystroke while the reader types. */
    if (first) { first.scrollIntoView({ block: "center", behavior: "auto" }); }
  }

  /* Every mark on the page is ours -- `mark` is not in the sanitizer's
     allowlist -- so this can take them all without asking, and normalize()
     puts the split text nodes back the way they were. */
  function clearSearch() {
    activeSearch = null;
    var root = content();
    if (!root) { return; }
    var marks = root.querySelectorAll("mark");
    for (var i = 0; i < marks.length; i++) {
      var mark = marks[i];
      var parent = mark.parentNode;
      if (!parent) { continue; }
      while (mark.firstChild) { parent.insertBefore(mark.firstChild, mark); }
      parent.removeChild(mark);
    }
    root.normalize();
  }

  /* Paper cannot be clicked, so a printed link that leaves the document says
     where it goes, after its text and in the muted colour (print.css). Not
     when the text already is the address, and never for an in-page anchor,
     whose target is on the same sheets. */
  function annotateLinksForPrint(root) {
    var links = root.querySelectorAll("a[href]");
    for (var i = 0; i < links.length; i++) {
      var link = links[i];
      var href = link.getAttribute("href") || "";
      if (!/^(https?|mailto):/i.test(href)) { continue; }
      if (link.closest("sup, .footnote")) { continue; }
      var shown = href.replace(/^mailto:/i, "");
      var text = (link.textContent || "").trim();
      var bare = shown.replace(/^https?:\/\//i, "").replace(/\/$/, "");
      if (text === shown || text === href || text === bare) { continue; }
      var note = document.createElement("span");
      note.className = "xedown-print-url";
      note.textContent = " (" + bare + ")";
      link.insertAdjacentElement("afterend", note);
    }
  }

  /* The highlighted markup of every `pre > code` block, in document order,
     or null for a block the highlighter left alone. The export reads this
     and nothing else back out of the page: everything around it is the
     host's own sanitized render, and each fragment is sanitized again. */
  function highlightedCode() {
    var root = content() || document.body;
    var blocks = root.querySelectorAll("pre > code");
    var out = [];
    for (var i = 0; i < blocks.length; i++) {
      var block = blocks[i];
      if (isMermaidBlock(block)) { out.push(null); continue; }
      if (block.closest && block.closest(".xedown-mermaid")) { out.push(null); continue; }
      out.push(block.classList.contains("hljs") ? block.innerHTML : null);
    }
    return JSON.stringify(out);
  }

  /* A drawing as the exporter's XML parser needs it: outerHTML would write
     `<br>` and `&nbsp;`, which are not XML. A link keeps its content and
     loses its address, so an exported diagram never links anywhere. */
  function exportableSvg(svg) {
    var copy = svg.cloneNode(true);
    var links = copy.querySelectorAll("a");
    for (var i = 0; i < links.length; i++) {
      var link = links[i];
      var inSvg = link.namespaceURI === svg.namespaceURI;
      var plain = document.createElementNS(link.namespaceURI, inSvg ? "g" : "span");
      ["id", "class", "style", "transform"].forEach(function (name) {
        if (link.hasAttribute(name)) { plain.setAttribute(name, link.getAttribute(name)); }
      });
      while (link.firstChild) { plain.appendChild(link.firstChild); }
      link.parentNode.replaceChild(plain, link);
    }
    return new XMLSerializer().serializeToString(copy);
  }

  function renderedMermaidBlocks() {
    var root = content() || document.body;
    var wrappers = root.querySelectorAll(".xedown-mermaid");
    var out = [];
    for (var i = 0; i < wrappers.length; i++) {
      var wrapper = wrappers[i];
      var render = wrapper.querySelector(".xedown-mermaid-render");
      var svg = render ? render.querySelector("svg") : null;
      var source = wrapper.getAttribute("data-xedown-mermaid-source") || "";
      out.push({
        source: source,
        svg: svg ? exportableSvg(svg) : null,
        error: wrapper.classList.contains("xedown-mermaid-error")
      });
    }
    return JSON.stringify(out);
  }

  /* A page for paper or for an exported file is never interacted with: no
     copy buttons, no long-line controls, nothing to capture for copying. An
     export page is read back and never shown, so only its highlighting
     matters. */
  function decorateForPaper(root) {
    highlight(root);
    renderMermaidBlocks(root);
    if (config.purpose === "print") {
      watchImages(root);
      annotateLinksForPrint(root);
    }
  }

  var mermaidInitialized = false;
  var mermaidNonceInstalled = false;

  function pageNonce() {
    try {
      var scripts = document.querySelectorAll("script[nonce], style[nonce]");
      for (var i = 0; i < scripts.length; i++) {
        var n = scripts[i].getAttribute("nonce");
        if (n) { return n; }
      }
    } catch (e) {}
    return "";
  }

  function installMermaidNonce() {
    if (mermaidNonceInstalled) { return; }
    var nonce = pageNonce();
    if (!nonce) { return; }
    try {
      var orig = document.createElement.bind(document);
      document.createElement = function (name) {
        var el = orig(name);
        if (String(name).toLowerCase() === "style") {
          try { el.setAttribute("nonce", nonce); } catch (e) {}
        }
        return el;
      };
      mermaidNonceInstalled = true;
    } catch (e) {}
  }

  function ensureMermaid() {
    if (typeof mermaid === "undefined") { return null; }
    installMermaidNonce();
    if (!mermaidInitialized) {
      try {
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          suppressErrorRendering: true,
          theme: config.dark ? "dark" : "default"
        });
        mermaidInitialized = true;
      } catch (e) {
        return null;
      }
    }
    return mermaid;
  }

  function mermaidSource(block) {
    var text = sources.get(block);
    if (typeof text !== "string") { text = block.textContent || ""; }
    return text;
  }

  function renderMermaidBlocks(root) {
    var engine = ensureMermaid();
    var blocks = root.querySelectorAll("pre > code.language-mermaid");
    if (!blocks.length) {
      if (mermaidPending === 0) { post({ type: "mermaidDone" }); }
      return;
    }
    if (!engine) {
      for (var i = 0; i < blocks.length; i++) {
        showMermaidError(blocks[i], "Mermaid renderer is not available.");
      }
      return;
    }
    var seq = ++mermaidRenderSeq;
    var previous = mermaidDrawn;
    var drawn = new Map();
    mermaidDrawn = drawn;
    function keep(source, svg) {
      if (!drawn.has(source)) { drawn.set(source, []); }
      drawn.get(source).push(svg);
    }
    for (var j = 0; j < blocks.length; j++) {
      (function (block, index) {
        var pre = block.parentNode;
        if (!pre || !pre.parentNode) { return; }
        if (pre.parentNode.classList && pre.parentNode.classList.contains("xedown-mermaid")) { return; }
        var source = mermaidSource(block);
        var wrapper = document.createElement("div");
        wrapper.className = "xedown-mermaid";
        wrapper.setAttribute("data-xedown-mermaid-source", source);
        var render = document.createElement("div");
        render.className = "xedown-mermaid-render";
        wrapper.appendChild(render);
        var details = document.createElement("details");
        details.className = "xedown-mermaid-source";
        var summary = document.createElement("summary");
        summary.textContent = "Mermaid source";
        var sourcePre = pre.cloneNode(true);
        /* The line belongs to the whole figure: inside a closed <details>
           it would place the block below its own drawing. */
        if (pre.hasAttribute("data-source-line")) {
          wrapper.setAttribute("data-source-line", pre.getAttribute("data-source-line"));
          sourcePre.removeAttribute("data-source-line");
        }
        details.appendChild(summary);
        details.appendChild(sourcePre);
        wrapper.appendChild(details);
        pre.parentNode.replaceChild(wrapper, pre);

        /* An unchanged diagram goes straight back in, so an edit elsewhere
           neither redraws it nor moves the page under the reader. */
        var ready = previous.get(source);
        if (ready && ready.length) {
          var same = ready.shift();
          render.innerHTML = same;
          wrapper.classList.add("xedown-mermaid-ready");
          keep(source, same);
          return;
        }

        var id = "xedown-mermaid-" + seq + "-" + index;
        mermaidPending += 1;
        Promise.resolve(engine.render(id, source)).then(function (result) {
          if (seq !== mermaidRenderSeq) { return; }
          if (!wrapper.parentNode) { return; }
          var svg = result && typeof result.svg === "string" ? result.svg : "";
          if (!svg) { throw new Error("Empty Mermaid output"); }
          render.innerHTML = svg;
          wrapper.classList.add("xedown-mermaid-ready");
          keep(source, svg);
          if (result && typeof result.bindFunctions === "function") {
            try { result.bindFunctions(render); } catch (e) {}
          }
        }).catch(function (err) {
          if (seq !== mermaidRenderSeq) { return; }
          if (!wrapper.parentNode) { return; }
          showMermaidErrorInWrapper(wrapper, err);
        }).finally(function () {
          var orphan = document.getElementById("d" + id);
          if (orphan && orphan.parentNode) { orphan.parentNode.removeChild(orphan); }
          mermaidPending = Math.max(0, mermaidPending - 1);
          if (mermaidPending === 0) { restoreHeldPlace(); }
          if (mermaidPending === 0) { post({ type: "mermaidDone" }); }
        });
      })(blocks[j], j);
    }
  }

  function showMermaidError(block, message) {
    var pre = block.parentNode;
    if (!pre || !pre.parentNode) { return; }
    var wrapper = document.createElement("div");
    wrapper.className = "xedown-mermaid xedown-mermaid-error";
    var msg = document.createElement("div");
    msg.className = "xedown-mermaid-message";
    msg.textContent = "Could not render Mermaid diagram: " + String(message || "unknown error");
    wrapper.appendChild(msg);
    wrapper.appendChild(pre.cloneNode(true));
    pre.parentNode.replaceChild(wrapper, pre);
  }

  function showMermaidErrorInWrapper(wrapper, err) {
    wrapper.classList.add("xedown-mermaid-error");
    /* With no drawing, the source is the content. */
    var folded = wrapper.querySelector("details.xedown-mermaid-source");
    if (folded) { folded.open = true; }
    var existing = wrapper.querySelector(".xedown-mermaid-message");
    if (!existing) {
      existing = document.createElement("div");
      existing.className = "xedown-mermaid-message";
      wrapper.insertBefore(existing, wrapper.firstChild);
    }
    var message = (err && err.message) ? err.message : String(err || "unknown error");
    existing.textContent = "Could not render Mermaid diagram: " + message;
  }

  function decorate(root) {
    if (config.purpose !== "preview") {
      decorateForPaper(root);
      return;
    }
    /* Before highlight(): what gets copied is what the author wrote, not
       what the highlighter left behind. */
    captureSources(root);
    highlight(root);
    renderMermaidBlocks(root);
    wrapCodeBlocks(root);
    applyCodeCopy(root);
    watchCodeBlocks(root);
    watchImages(root);
    wrapWideTables(root);
    collectLineAnchors();
    watchFootnotes(root);
    watchZoomableImages(root);
  }

  function maxScroll() {
    return Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
  }

  function getScroll() {
    var limit = maxScroll();
    return limit > 0 ? (window.scrollY / limit) : 0;
  }

  /* A drawing arrives after the page was placed and changes its height, so
     the same placement is made once more -- unless the reader has scrolled. */
  function holdPlace(again) {
    heldPlace = mermaidPending > 0 ? { again: again, y: window.scrollY } : null;
  }

  function restoreHeldPlace() {
    var held = heldPlace;
    heldPlace = null;
    if (held && Math.abs(window.scrollY - held.y) < 2) { held.again(); }
  }

  function setScroll(fraction) {
    var value = Number(fraction);
    if (!isFinite(value) || value <= 0) { window.scrollTo(0, 0); }
    else { window.scrollTo(0, Math.round(maxScroll() * Math.min(value, 1))); }
    holdPlace(function () { setScroll(fraction); });
    reportScroll();
  }

  /* Keeping the reader's place across a mode switch. Every top-level block
     carries the buffer line it starts on (data-source-line, added by the
     renderer). Between two tagged blocks, a position is interpolated both
     ways -- halfway down a 40-row table is halfway down its 40 source lines
     -- so a long block does not snap the reader back to its first line.

     Elements are gathered once per decorate(), in document order. A line
     that goes backwards is dropped: it can only have come from raw HTML in
     the document writing its own attribute, and binary search needs the
     lines and the positions to rise together. */
  var lineAnchors = [];

  function collectLineAnchors() {
    var root = content() || document.body;
    var found = root.querySelectorAll("[data-source-line]");
    var kept = [];
    var last = -1;
    for (var i = 0; i < found.length; i++) {
      var raw = found[i].getAttribute("data-source-line");
      if (!/^[0-9]{1,9}$/.test(raw)) { continue; }
      var line = parseInt(raw, 10);
      if (line < last) { continue; }
      kept.push({ element: found[i], line: line });
      last = line;
    }
    lineAnchors = kept;
  }

  /* Positions are read lazily, inside the searches, so a report costs a
     handful of layout reads rather than one per block. Tagged blocks are
     top-level Markdown blocks -- raw HTML is never parsed, so nothing inside
     a <details> carries a line -- which is why every one of them has a box
     and the positions rise with the lines. */
  function anchorTop(index) {
    return lineAnchors[index].element.getBoundingClientRect().top + window.scrollY;
  }

  /* The last anchor whose top is at or above `y`, or -1. */
  function lastAtOrAboveTop(y) {
    var low = 0, high = lineAnchors.length - 1, found = -1;
    while (low <= high) {
      var middle = (low + high) >> 1;
      if (anchorTop(middle) <= y) { found = middle; low = middle + 1; }
      else { high = middle - 1; }
    }
    return found;
  }

  /* The last anchor whose line is at or above `line`, or -1. */
  function lastAtOrAboveLine(line) {
    var low = 0, high = lineAnchors.length - 1, found = -1;
    while (low <= high) {
      var middle = (low + high) >> 1;
      if (lineAnchors[middle].line <= line) { found = middle; low = middle + 1; }
      else { high = middle - 1; }
    }
    return found;
  }

  function atEnd() {
    var limit = maxScroll();
    return limit > 0 && window.scrollY >= limit - 1;
  }

  /* Where the reader is: the block at the top of the view, the line of the
     block after it, and how far between the two the view starts. The last
     block has no successor, so its fraction is through its own height and
     the host runs it to the end of the buffer. `end` says the page is
     scrolled as far as it goes, which no line can say: the last lines of a
     document can never reach the top of the view. */
  function locate() {
    if (!lineAnchors.length) { return null; }
    var y = window.scrollY;
    var index = lastAtOrAboveTop(y);
    if (index < 0) {
      /* Above the first block: from the top of the buffer down to it. */
      var headTop = anchorTop(0);
      return { line: 0, next: lineAnchors[0].line,
               fraction: headTop > 0 ? y / headTop : 0, end: atEnd() };
    }
    var top = anchorTop(index);
    var next = index + 1 < lineAnchors.length ? index + 1 : -1;
    var span = next >= 0 ? anchorTop(next) - top
                         : lineAnchors[index].element.getBoundingClientRect().height;
    var fraction = span > 0 ? Math.min(Math.max((y - top) / span, 0), 1) : 0;
    return { line: lineAnchors[index].line,
             next: next >= 0 ? lineAnchors[next].line : null,
             fraction: fraction, end: atEnd() };
  }

  /* The inverse of locate(): put buffer line `line` (fractional) at the top
     of the view. `lineCount` closes the last block's span. With nothing
     tagged -- an error page, a document too large to preview yet -- the
     plain fraction is used instead, as it was before line tags existed. */
  function scrollToLine(line, lineCount, fallback) {
    var target = Number(line);
    if (!lineAnchors.length || !isFinite(target)) { setScroll(fallback); return; }
    var y;
    var index = lastAtOrAboveLine(target);
    if (index < 0) {
      var first = lineAnchors[0];
      y = first.line > 0 ? anchorTop(0) * Math.max(target, 0) / first.line : 0;
    } else {
      var current = lineAnchors[index];
      var top = anchorTop(index);
      var hasNext = index + 1 < lineAnchors.length;
      var endLine = hasNext ? lineAnchors[index + 1].line
                            : Math.max(Number(lineCount) || 0, current.line + 1);
      var span = hasNext ? anchorTop(index + 1) - top
                         : current.element.getBoundingClientRect().height;
      var lines = endLine - current.line;
      var fraction = lines > 0
        ? Math.min(Math.max((target - current.line) / lines, 0), 1) : 0;
      y = top + fraction * span;
    }
    window.scrollTo(0, Math.round(Math.min(Math.max(y, 0), maxScroll())));
    holdPlace(function () { scrollToLine(line, lineCount, fallback); });
    reportScroll();
  }

  /* Immediate, not throttled: called after the host has placed the view,
     so the host's idea of where the reader is never lags a restore. */
  function reportScroll() {
    post({ type: "scroll", value: getScroll(), anchor: locate() });
  }

  /* Content width and text size are two custom properties the base
     stylesheet already reads, so writing them here reflows the document
     without re-parsing the Markdown or re-running highlight.js — and the
     browser keeps its own pixel scroll offset rather than us restoring an
     approximate fraction. A full reload still carries the same two values in
     its emitted stylesheet, so the two paths agree. */
  function setMetrics(widthRem, sizePx) {
    var root = document.documentElement.style;
    var width = Number(widthRem);
    var size = Number(sizePx);
    if (isFinite(width) && width > 0) {
      root.setProperty("--xedown-content-width", width + "rem");
    }
    if (isFinite(size) && size > 0) {
      root.setProperty("--xedown-text-size", size + "px");
    }
    /* A bigger font can make a block that fitted overflow, without <pre>
       itself changing size -- which is all the ResizeObserver can see. */
    refreshCodeBlocks();
    /* A narrower column can shrink an image that fitted, and back. */
    refreshZoomable();
  }

  /* xed's tab width for the view, which `pre code` reads as `tab-size`.
     Same route as setMetrics, and the same rule for junk: anything but a
     whole number in GtkSourceView's own range (1-32) leaves the page as it
     was. A full reload carries the value in its stylesheet instead. */
  function setTabSize(columns) {
    var size = Number(columns);
    if (!(size >= 1 && size <= 32 && size === Math.floor(size))) { return; }
    document.documentElement.style.setProperty("--xedown-tab-size", String(size));
    var root = content() || document.body;
    var wrapped = root.querySelectorAll(".xedown-wrapped pre > code");
    for (var i = 0; i < wrapped.length; i++) { hangLines(wrapped[i]); }
    /* Tabbed lines grow or shrink, so a block can start or stop overflowing. */
    refreshCodeBlocks();
  }

  /* The direction rides along with every body swap rather than having an
     entry point of its own: under `auto` it is a function of the content, so
     the two always change together. Anything that is not one of the two real
     values is ignored, so a bad host call leaves the attribute as it was
     instead of writing junk into it. */
  function replaceBody(html, dir) {
    var target = content();
    if (!target) { return; }
    var previous = getScroll();
    var search = activeSearch;
    if (dir === "ltr" || dir === "rtl") { target.setAttribute("dir", dir); }
    /* Both belong to elements the swap is about to destroy. */
    hideFootnote();
    closeImage(false);
    target.innerHTML = html;
    decorate(target);
    setScroll(previous);
    /* The swap took the marks with it. Re-running the same query reports the
       new count, and the host clamps the current match into it. */
    if (search) { runSearch(search.query, search.caseSensitive, search.token); }
  }

  function scrollToAnchor(name) {
    if (!name) { return false; }
    var target = document.getElementById(name);
    if (!target) {
      var named = document.getElementsByName(name);
      target = named.length ? named[0] : null;
    }
    if (!target) { return false; }
    rememberPlace();
    /* Smooth only for this explicit, user-initiated jump — never for the
       scroll-position restore in replaceBody, which must stay instant so
       it does not animate on every keystroke-driven re-render. */
    target.scrollIntoView({
      block: "start",
      behavior: prefersReducedMotion() ? "auto" : "smooth"
    });
    return true;
  }

  /* --- Back after a jump ----------------------------------------------
     Every explicit jump -- an in-page link, a footnote, the outline, the
     broken-link list -- first remembers where the reader was; Alt+Left or
     the mouse's back button returns there. Only those: a mode switch, a
     restore or a following pane moves the view too, and none of them is a
     place the reader chose to leave. A place is kept by block and offset,
     not by pixel, so a re-render while side by side does not shift it; the
     list goes with the page on a reload. */
  var MAX_PLACES = 50;
  var places = [];

  function spanAt(index) {
    return index + 1 < lineAnchors.length
      ? anchorTop(index + 1) - anchorTop(index)
      : lineAnchors[index].element.getBoundingClientRect().height;
  }

  function currentPlace() {
    var y = window.scrollY;
    if (!lineAnchors.length) { return { y: y }; }
    if (atEnd()) { return { y: y, end: true }; }
    var index = lastAtOrAboveTop(y);
    if (index < 0) {
      var head = anchorTop(0);
      return { y: y, before: true, fraction: head > 0 ? y / head : 0 };
    }
    var span = spanAt(index);
    return { y: y, line: lineAnchors[index].line,
             fraction: span > 0 ? (y - anchorTop(index)) / span : 0 };
  }

  function placeTop(place) {
    if (!lineAnchors.length || place.line === undefined && !place.before && !place.end) {
      return place.y;
    }
    if (place.end) { return maxScroll(); }
    if (place.before) { return anchorTop(0) * place.fraction; }
    var index = lastAtOrAboveLine(place.line);
    if (index < 0) { return place.y; }
    return anchorTop(index) + place.fraction * spanAt(index);
  }

  function rememberPlace() {
    var place = currentPlace();
    var last = places.length ? places[places.length - 1] : null;
    /* Two jumps from the same spot leave one way back to it. */
    if (last && Math.abs(placeTop(last) - place.y) < 2) { return; }
    places.push(place);
    if (places.length > MAX_PLACES) { places.shift(); }
  }

  function goBack() {
    if (!places.length) { return false; }
    var y = placeTop(places.pop());
    window.scrollTo({
      top: Math.round(Math.min(Math.max(y, 0), maxScroll())),
      behavior: prefersReducedMotion() ? "auto" : "smooth"
    });
    return true;
  }

  document.addEventListener("keydown", function (event) {
    if (event.defaultPrevented || config.purpose !== "preview") { return; }
    var back = event.key === "BrowserBack" ||
      (event.key === "ArrowLeft" && event.altKey &&
       !event.ctrlKey && !event.shiftKey && !event.metaKey);
    if (back && goBack()) { event.preventDefault(); }
  });

  /* The mouse's back button never reaches the page -- WebKit takes it --
     so the host catches it and calls goBack(). */

  /* --- Footnote preview -----------------------------------------------
     Hovering or focusing a footnote reference shows the note itself beside
     it. The note is copied from the page -- already sanitized, already
     decorated -- with its ids, line tags, buttons and way back taken out.
     Mounted outside the content, so search never counts a note twice. */
  var FOOTNOTE_SHOW_MS = 250;
  var FOOTNOTE_HIDE_MS = 250;
  var FOOTNOTE_GAP_PX = 6;
  var footnoteTip = null;
  var footnoteFor = null;
  var footnoteShowTimer = 0;
  var footnoteHideTimer = 0;

  /* The note a reference points at: an <li> in the footnotes list, and
     nothing else -- a link a document wrote to look like a reference finds
     no note, and so shows nothing. */
  function footnoteOf(link) {
    var href = link.getAttribute("href") || "";
    var holder = link.parentNode;
    if (href.indexOf("#fn") !== 0 || !holder || holder.tagName !== "SUP" ||
        (holder.id || "").indexOf("fnref") !== 0) { return null; }
    var id;
    try { id = decodeURIComponent(href.slice(1)); } catch (e) { return null; }
    var note = document.getElementById(id);
    if (!note || note.tagName !== "LI" || !note.closest("div.footnote")) { return null; }
    return note;
  }

  function footnoteCopy(note) {
    var copy = document.createElement("div");
    for (var child = note.firstChild; child; child = child.nextSibling) {
      copy.appendChild(child.cloneNode(true));
    }
    var strip = copy.querySelectorAll('a[href^="#fnref"], button, .xedown-code-hint');
    for (var i = 0; i < strip.length; i++) { strip[i].parentNode.removeChild(strip[i]); }
    var all = copy.querySelectorAll("*");
    for (var j = 0; j < all.length; j++) {
      all[j].removeAttribute("id");
      all[j].removeAttribute("name");
      all[j].removeAttribute("data-source-line");
    }
    return copy;
  }

  function ensureFootnoteTip() {
    if (footnoteTip) { return footnoteTip; }
    footnoteTip = document.createElement("div");
    footnoteTip.className = "xedown-footnote-tip";
    footnoteTip.id = "xedown-footnote-tip";
    footnoteTip.setAttribute("role", "tooltip");
    footnoteTip.hidden = true;
    footnoteTip.addEventListener("mouseenter", function () {
      window.clearTimeout(footnoteHideTimer);
    });
    footnoteTip.addEventListener("mouseleave", scheduleHideFootnote);
    document.body.appendChild(footnoteTip);
    return footnoteTip;
  }

  function placeFootnoteTip(link) {
    var tip = footnoteTip;
    var rect = link.getBoundingClientRect();
    var width = tip.offsetWidth;
    var height = tip.offsetHeight;
    var view = document.documentElement.clientWidth;
    var left = isRightToLeft(link) ? rect.right - width : rect.left;
    left = Math.min(Math.max(left, 8), Math.max(8, view - width - 8));
    var below = window.innerHeight - rect.bottom;
    var top = (below >= height + FOOTNOTE_GAP_PX + 8 || rect.top < below)
      ? rect.bottom + FOOTNOTE_GAP_PX
      : rect.top - height - FOOTNOTE_GAP_PX;
    /* Physical on purpose: both come from getBoundingClientRect, which is
       physical in either direction (the RTL case is chosen above). */
    tip.style.left = Math.round(left + window.scrollX) + "px";
    tip.style.top = Math.round(top + window.scrollY) + "px";
  }

  function showFootnote(link) {
    window.clearTimeout(footnoteShowTimer);
    window.clearTimeout(footnoteHideTimer);
    var note = footnoteOf(link);
    if (!note) { return; }
    var tip = ensureFootnoteTip();
    if (footnoteFor !== link) {
      hideFootnote();
      tip.replaceChildren(footnoteCopy(note));
      footnoteFor = link;
    }
    tip.hidden = false;
    placeFootnoteTip(link);
    link.setAttribute("aria-describedby", tip.id);
    reportOverlay();
  }

  function hideFootnote() {
    window.clearTimeout(footnoteShowTimer);
    window.clearTimeout(footnoteHideTimer);
    if (footnoteFor) { footnoteFor.removeAttribute("aria-describedby"); }
    footnoteFor = null;
    if (footnoteTip) {
      footnoteTip.hidden = true;
      footnoteTip.replaceChildren();
    }
    reportOverlay();
  }

  function scheduleHideFootnote() {
    window.clearTimeout(footnoteShowTimer);
    window.clearTimeout(footnoteHideTimer);
    footnoteHideTimer = window.setTimeout(hideFootnote, FOOTNOTE_HIDE_MS);
  }

  function watchFootnotes(root) {
    var links = root.querySelectorAll('sup[id^="fnref"] > a[href^="#fn"]');
    for (var i = 0; i < links.length; i++) {
      (function (link) {
        if (!footnoteOf(link)) { return; }
        link.addEventListener("mouseenter", function () {
          window.clearTimeout(footnoteHideTimer);
          window.clearTimeout(footnoteShowTimer);
          footnoteShowTimer = window.setTimeout(function () {
            showFootnote(link);
          }, FOOTNOTE_SHOW_MS);
        });
        link.addEventListener("mouseleave", scheduleHideFootnote);
        link.addEventListener("focus", function () { showFootnote(link); });
        link.addEventListener("blur", scheduleHideFootnote);
        /* Following it is the other way to read the note. */
        link.addEventListener("click", hideFootnote);
      })(links[i]);
    }
  }

  /* xed takes Escape before the page sees it, so the host is told when
     there is something for Escape to close, and calls dismiss(). */
  var overlayReported = false;
  function reportOverlay() {
    var open = !!(viewer || footnoteFor);
    if (open === overlayReported) { return; }
    overlayReported = open;
    post({ type: "overlay", open: open });
  }

  function dismiss() {
    if (viewer) { closeImage(true); } else { hideFootnote(); }
    reportOverlay();
  }

  /* --- An image full size ---------------------------------------------
     An image the column has shrunk opens over a dimmed page, as large as
     the pane allows and never past its own size. The same address as the
     image on the page, so nothing new is fetched: a file is read from the
     page's own cache, and an allowed web image from xedown's. An image
     inside a link stays the link's -- a badge must still go where it
     points -- and an image shown at its own size has nothing to open. */
  var viewer = null;
  var viewerReturn = null;

  function isShrunk(image) {
    return image.naturalWidth > 0 &&
      (image.naturalWidth > image.clientWidth + 1 ||
       image.naturalHeight > image.clientHeight + 1);
  }

  function updateZoomable(image) {
    var on = !image.closest("a") && isShrunk(image);
    if (on === image.classList.contains("xedown-zoomable")) { return; }
    toggleClass(image, "xedown-zoomable", on);
    if (on) {
      image.setAttribute("tabindex", "0");
      image.setAttribute("role", "button");
      var alt = image.getAttribute("alt") || "";
      image.setAttribute("aria-label",
                         alt ? "View full size: " + alt : "View image full size");
    } else {
      image.removeAttribute("tabindex");
      image.removeAttribute("role");
      image.removeAttribute("aria-label");
    }
  }

  function refreshZoomable() {
    var root = content();
    if (!root || config.purpose !== "preview") { return; }
    var images = root.querySelectorAll("img");
    for (var i = 0; i < images.length; i++) { updateZoomable(images[i]); }
  }

  function watchZoomableImages(root) {
    var images = root.querySelectorAll("img");
    for (var i = 0; i < images.length; i++) {
      (function (image) {
        image.addEventListener("load", function () { updateZoomable(image); });
        if (image.complete) { updateZoomable(image); }
        image.addEventListener("click", function (event) {
          if (!image.classList.contains("xedown-zoomable")) { return; }
          event.preventDefault();
          openImage(image);
        });
        image.addEventListener("keydown", function (event) {
          if (!image.classList.contains("xedown-zoomable")) { return; }
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            openImage(image);
          }
        });
      })(images[i]);
    }
  }

  var VIEWER_KEYS = { ArrowUp: 1, ArrowDown: 1, ArrowLeft: 1, ArrowRight: 1,
                      PageUp: 1, PageDown: 1, Home: 1, End: 1, " ": 1, Tab: 1 };

  function openImage(image) {
    closeImage(false);
    hideFootnote();
    viewer = document.createElement("div");
    viewer.className = "xedown-image-viewer";
    viewer.setAttribute("role", "dialog");
    viewer.setAttribute("aria-modal", "true");
    viewer.setAttribute("aria-label", image.getAttribute("alt") || "Image");
    viewer.tabIndex = -1;
    var full = document.createElement("img");
    full.className = "xedown-image-viewer-image";
    full.src = image.currentSrc || image.src;
    full.alt = image.getAttribute("alt") || "";
    viewer.appendChild(full);
    viewer.addEventListener("click", function () { closeImage(true); });
    /* The page under it stays where it is -- and, side by side, so does
       the source that follows it. */
    viewer.addEventListener("wheel", function (event) { event.preventDefault(); },
                            { passive: false });
    viewer.addEventListener("keydown", function (event) {
      if (event.key === "Escape" || event.key === "Enter") {
        event.preventDefault();
        event.stopPropagation();
        closeImage(true);
      } else if (VIEWER_KEYS[event.key]) {
        event.preventDefault();
      }
    });
    viewerReturn = image;
    document.body.appendChild(viewer);
    viewer.focus();
    reportOverlay();
  }

  function closeImage(restoreFocus) {
    if (!viewer) { return; }
    viewer.parentNode.removeChild(viewer);
    viewer = null;
    var back = viewerReturn;
    viewerReturn = null;
    if (restoreFocus && back && back.isConnected) { back.focus({ preventScroll: true }); }
    reportOverlay();
  }

  /* --- Copy with formatting -------------------------------------------
     The selection -- or the whole document, when asked for or when nothing
     in it is selected -- as HTML for the host to clean and put on the
     clipboard. Only what means something here is taken out on this side:
     buttons, a code block's hint, front matter, a broken image's message
     (it names a path on this machine), and any image the receiver could
     only fetch from the web, which leaves its alt text. Everything else is
     the host's job. */
  function copyFragment(whole) {
    var root = content();
    if (!root) { return JSON.stringify(""); }
    var holder = document.createElement("div");
    var selection = window.getSelection();
    var used = false;
    if (!whole && selection && !selection.isCollapsed) {
      for (var i = 0; i < selection.rangeCount; i++) {
        var range = selection.getRangeAt(i);
        if (!root.contains(range.commonAncestorContainer)) { continue; }
        holder.appendChild(range.cloneContents());
        used = true;
      }
    }
    if (!used) {
      for (var child = root.firstChild; child; child = child.nextSibling) {
        holder.appendChild(child.cloneNode(true));
      }
    }
    var drop = holder.querySelectorAll(
      "button, .xedown-code-hint, .front-matter, .xedown-image-error");
    for (var j = 0; j < drop.length; j++) {
      if (drop[j].parentNode) { drop[j].parentNode.removeChild(drop[j]); }
    }
    var images = holder.querySelectorAll("img");
    for (var k = 0; k < images.length; k++) {
      var src = images[k].getAttribute("src") || "";
      if (!/^(file:|data:image\/)/i.test(src)) {
        images[k].parentNode.replaceChild(
          document.createTextNode(images[k].getAttribute("alt") || ""), images[k]);
      }
    }
    return JSON.stringify(holder.innerHTML);
  }

  /* A zoom changes the viewport in CSS pixels, which can tip a block either
     way; so can any resize the per-block observer would not see. The same
     goes for whether an image is shrunk. */
  window.addEventListener("resize", refreshCodeBlocks);
  window.addEventListener("resize", refreshZoomable);

  /* Every 120ms on its own; every frame while another pane follows this
     one (side by side), where a slower report visibly drags the source
     along behind. */
  var reportPending = false;
  var follow = false;
  function settleReport() {
    reportPending = false;
    reportScroll();
  }
  window.addEventListener("scroll", function () {
    if (reportPending) { return; }
    reportPending = true;
    if (follow) {
      window.requestAnimationFrame(settleReport);
    } else {
      window.setTimeout(settleReport, 120);
    }
  });

  function setFollow(on) {
    follow = !!on;
  }

  window.xedown = {
    replaceBody: replaceBody,
    setScroll: setScroll,
    getScroll: getScroll,
    scrollToLine: scrollToLine,
    setFollow: setFollow,
    scrollToAnchor: scrollToAnchor,
    rememberPlace: rememberPlace,
    dismiss: dismiss,
    copyFragment: copyFragment,
    goBack: goBack,
    setMetrics: setMetrics,
    setTabSize: setTabSize,
    setConfig: setConfig,
    copyResult: copyResult,
    search: runSearch,
    setSearchIndex: setSearchIndex,
    clearSearch: clearSearch,
    setImageMessage: setImageMessage,
    setWrapped: setWrapped,
    highlightedCode: highlightedCode,
    renderedMermaidBlocks: renderedMermaidBlocks,
    mermaidPendingCount: function () { return mermaidPending; }
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      decorate(content() || document.body);
    });
  } else {
    decorate(content() || document.body);
  }

  /* WebKit's `load-changed: FINISHED` does not arrive while an <img>
     subresource is still in flight -- a remote image outstanding at load
     time would otherwise hold FINISHED back for as long as the fetch takes,
     delaying the scroll restore and a re-issued search on every full page
     load. DOMContentLoaded needs neither, so the host treats whichever of
     this message or FINISHED arrives first as the page being ready (see
     `_on_page_ready` in preview.py). */
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      post({ type: "ready" });
    });
  } else {
    post({ type: "ready" });
  }
})();
