// Project Jini — Optimized Build Plan (V2) — DOCX generator
// Skill-compliant: R1 cover recipe (GO-1 palette), 3-section architecture, TOC, Profile A formal fonts.
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell,
  Header, Footer, PageNumber, NumberFormat, AlignmentType, HeadingLevel,
  WidthType, BorderStyle, ShadingType, SectionType, TableLayoutType,
  TableOfContents, LevelFormat, PageBreak,
} = require("docx");
const fs = require("fs");

// ---------------- Palette: GO-1 Graphite Orange (proposal/PRD family) ----------------
const PAL = {
  bg: "1A2330", accent: "D4875A", ink: "1A2330",
  cover: { titleColor: "FFFFFF", subtitleColor: "B0B8C0", metaColor: "90989F", footerColor: "687078" },
  table: { headerBg: "D4875A", headerText: "FFFFFF", accentLine: "D4875A", innerLine: "DDD0C8", surface: "F8F0EB" },
};

// ---------------- Shared border constants ----------------
const NB = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
const allNoBorders = { top: NB, bottom: NB, left: NB, right: NB, insideHorizontal: NB, insideVertical: NB };
const noBorders = { top: NB, bottom: NB, left: NB, right: NB };

// ---------------- Cover layout math (design-system, width-aware for English) ----------------
function estimateTextWidth(text, pt) {
  let w = 0;
  for (const ch of text) {
    const code = ch.codePointAt(0);
    const isCJK = (code >= 0x4E00 && code <= 0x9FFF) || (code >= 0x3400 && code <= 0x4DBF) ||
      (code >= 0x3000 && code <= 0x303F) || (code >= 0xFF00 && code <= 0xFFEF) ||
      (code >= 0x2E80 && code <= 0x2EFF);
    w += isCJK ? pt * 20 : pt * 11;
  }
  return w;
}

function splitTitleLines(title, charsPerLine) {
  if (title.length <= charsPerLine) return [title];
  const breakAfter = new Set([...",.;:!?", ..."-_/", ..." \t"]);
  const lines = [];
  let remaining = title;
  while (remaining.length > charsPerLine) {
    let breakAt = -1;
    for (let i = charsPerLine; i >= Math.floor(charsPerLine * 0.6); i--) {
      if (i < remaining.length && breakAfter.has(remaining[i - 1])) { breakAt = i; break; }
    }
    if (breakAt === -1) {
      const limit = Math.min(remaining.length, Math.ceil(charsPerLine * 1.3));
      for (let i = charsPerLine + 1; i < limit; i++) {
        if (breakAfter.has(remaining[i - 1])) { breakAt = i; break; }
      }
    }
    if (breakAt === -1) breakAt = charsPerLine;
    lines.push(remaining.slice(0, breakAt).trim());
    remaining = remaining.slice(breakAt).trim();
  }
  if (remaining) lines.push(remaining);
  if (lines.length > 1 && lines[lines.length - 1].length <= 2) {
    const last = lines.pop();
    lines[lines.length - 1] += " " + last;
  }
  return lines;
}

function calcTitleLayout(title, maxWidthTwips, preferredPt = 40, minPt = 24) {
  const chars = [...title].length || 1;
  const charsPerLine = (pt) => Math.max(2, Math.floor(maxWidthTwips / (estimateTextWidth(title, pt) / chars)));
  let titlePt = preferredPt, lines;
  while (titlePt >= minPt) {
    const cpl = charsPerLine(titlePt);
    lines = splitTitleLines(title, cpl);
    if (lines.length <= 3) break;
    titlePt -= 2;
  }
  if (!lines || lines.length > 3) {
    lines = splitTitleLines(title, charsPerLine(minPt));
    titlePt = minPt;
  }
  return { titlePt, titleLines: lines };
}

function calcCoverSpacing(params) {
  const {
    titleLineCount = 1, titlePt = 36, hasSubtitle = false, hasEnglishLabel = false,
    metaLineCount = 0, fixedHeight = 800, pageHeight = 16838, marginTop = 0, marginBottom = 0,
  } = params;
  const SAFETY = 1200;
  const usableHeight = pageHeight - marginTop - marginBottom - SAFETY;
  const titleHeight = titleLineCount * (titlePt * 23 + 200);
  const subtitleHeight = hasSubtitle ? (12 * 23 + 600) : 0;
  const englishLabelHeight = hasEnglishLabel ? (9 * 23 + 600) : 0;
  const metaHeight = metaLineCount * (10 * 23 + 100);
  const implicitParaHeight = 3 * 300;
  const contentHeight = titleHeight + subtitleHeight + englishLabelHeight + metaHeight + fixedHeight + implicitParaHeight;
  const remainingSpace = usableHeight - contentHeight;
  const safeRemaining = Math.max(remainingSpace, 400);
  const FOOTER_MIN = 800;
  const rawTop = Math.floor(safeRemaining * 0.45);
  const rawBottom = Math.floor(safeRemaining * 0.45);
  const bottomSpacing = Math.max(rawBottom, FOOTER_MIN);
  const topSpacing = Math.max(rawTop - Math.max(0, FOOTER_MIN - rawBottom), 400);
  const midSpacing = Math.max(safeRemaining - topSpacing - bottomSpacing, 0);
  return { topSpacing, midSpacing, bottomSpacing };
}

// ---------------- Recipe R1: Pure Paragraph Cover (left-aligned) ----------------
function buildCoverR1(config) {
  const P = config.palette;
  const padL = 1200, padR = 800;
  const availableWidth = 11906 - padL - padR - 300;
  const { titlePt, titleLines } = calcTitleLayout(config.title, availableWidth, 40, 24);
  const titleSize = titlePt * 2;
  const spacing = calcCoverSpacing({
    titleLineCount: titleLines.length, titlePt,
    hasSubtitle: !!config.subtitle, hasEnglishLabel: !!config.englishLabel,
    metaLineCount: (config.metaLines || []).length,
    fixedHeight: 400, marginTop: 0, marginBottom: 0,
  });
  const accentLeft = { style: BorderStyle.SINGLE, size: 8, color: P.accent, space: 12 };
  const children = [];

  children.push(new Paragraph({ spacing: { before: spacing.topSpacing } }));

  if (config.englishLabel) {
    children.push(new Paragraph({
      indent: { left: padL, right: padR }, spacing: { after: 500 },
      border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: P.accent, space: 8 } },
      children: [new TextRun({
        text: config.englishLabel.split("").join("  "),
        size: 18, color: P.accent, font: { ascii: "Calibri", eastAsia: "SimHei" }, characterSpacing: 40,
      })],
    }));
  }

  for (let i = 0; i < titleLines.length; i++) {
    children.push(new Paragraph({
      indent: { left: padL },
      spacing: { after: i < titleLines.length - 1 ? 100 : 300, line: Math.ceil(titlePt * 23), lineRule: "atLeast" },
      children: [new TextRun({
        text: titleLines[i], size: titleSize, bold: true,
        color: P.cover.titleColor, font: { eastAsia: "SimHei", ascii: "Arial" },
      })],
    }));
  }

  if (config.subtitle) {
    children.push(new Paragraph({
      indent: { left: padL }, spacing: { after: 800 },
      children: [new TextRun({
        text: config.subtitle, size: 24, color: P.cover.subtitleColor,
        font: { eastAsia: "Microsoft YaHei", ascii: "Arial" },
      })],
    }));
  }

  for (const line of (config.metaLines || [])) {
    children.push(new Paragraph({
      indent: { left: padL + 200 }, spacing: { after: 80 },
      border: { left: accentLeft },
      children: [new TextRun({
        text: line, size: 24, color: P.cover.metaColor,
        font: { eastAsia: "Microsoft YaHei", ascii: "Arial" },
      })],
    }));
  }

  children.push(new Paragraph({ spacing: { before: spacing.bottomSpacing } }));

  children.push(new Paragraph({
    indent: { left: padL, right: padR },
    border: { top: { style: BorderStyle.SINGLE, size: 2, color: P.accent, space: 8 } },
    spacing: { before: 200 },
    children: [
      new TextRun({ text: config.footerLeft || "", size: 16, color: P.cover.footerColor, font: { ascii: "Arial" } }),
      new TextRun({ text: "                                        " }),
      new TextRun({ text: config.footerRight || "", size: 16, color: P.cover.footerColor, font: { ascii: "Arial" } }),
    ],
  }));

  return [new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    layout: TableLayoutType.FIXED,
    borders: allNoBorders,
    rows: [new TableRow({
      height: { value: 16838, rule: "exact" },
      children: [new TableCell({
        shading: { type: ShadingType.CLEAR, fill: P.bg }, borders: noBorders,
        children,
      })],
    })],
  })];
}

// ---------------- Body builders ----------------
function h1(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_1,
    spacing: { before: 400, after: 200, line: 312 },
    children: [new TextRun({ text, bold: true, size: 32, color: PAL.ink, font: { ascii: "Times New Roman", eastAsia: "SimHei" } })],
  });
}
function h2(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_2,
    spacing: { before: 280, after: 140, line: 312 },
    children: [new TextRun({ text, bold: true, size: 28, color: PAL.ink, font: { ascii: "Times New Roman", eastAsia: "SimHei" } })],
  });
}
function body(text, opts = {}) {
  return new Paragraph({
    alignment: AlignmentType.JUSTIFIED,
    spacing: { after: 160, line: 312 },
    children: [new TextRun({
      text, size: 24, color: "000000",
      font: { ascii: "Times New Roman", eastAsia: "SimSun" },
      bold: !!opts.bold, italics: !!opts.italics,
    })],
  });
}
function numItem(reference, text) {
  return new Paragraph({
    numbering: { reference, level: 0 },
    alignment: AlignmentType.LEFT,
    spacing: { after: 100, line: 312 },
    children: [new TextRun({ text, size: 24, color: "000000", font: { ascii: "Times New Roman", eastAsia: "SimSun" } })],
  });
}
function caption(text) {
  return new Paragraph({
    keepNext: true,
    alignment: AlignmentType.LEFT,
    spacing: { before: 200, after: 100, line: 312 },
    children: [new TextRun({ text, bold: true, size: 21, color: PAL.ink, font: { ascii: "Times New Roman", eastAsia: "SimHei" } })],
  });
}
function cellPara(text, opts = {}) {
  return new Paragraph({
    alignment: AlignmentType.LEFT,
    spacing: { line: 312, after: 40 },
    children: [new TextRun({
      text, size: 21, bold: !!opts.bold,
      color: opts.color || "000000",
      font: { ascii: "Times New Roman", eastAsia: opts.bold ? "SimHei" : "SimSun" },
    })],
  });
}
function mkTable(headers, rows, widths) {
  const headerRow = new TableRow({
    tableHeader: true, cantSplit: true,
    children: headers.map((t, i) => new TableCell({
      children: [cellPara(t, { bold: true, color: PAL.table.headerText })],
      shading: { type: ShadingType.CLEAR, fill: PAL.table.headerBg },
      margins: { top: 80, bottom: 80, left: 120, right: 120 },
      width: { size: widths[i], type: WidthType.PERCENTAGE },
    })),
  });
  const dataRows = rows.map((r, ri) => new TableRow({
    cantSplit: true,
    children: r.map((t, i) => new TableCell({
      children: [cellPara(t)],
      shading: ri % 2 === 1 ? { type: ShadingType.CLEAR, fill: PAL.table.surface } : undefined,
      margins: { top: 70, bottom: 70, left: 120, right: 120 },
      width: { size: widths[i], type: WidthType.PERCENTAGE },
    })),
  }));
  return new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    borders: {
      top: { style: BorderStyle.SINGLE, size: 6, color: PAL.table.accentLine },
      bottom: { style: BorderStyle.SINGLE, size: 6, color: PAL.table.accentLine },
      left: NB, right: NB,
      insideHorizontal: { style: BorderStyle.SINGLE, size: 4, color: PAL.table.innerLine },
      insideVertical: NB,
    },
    rows: [headerRow, ...dataRows],
  });
}
function pageHeader() {
  return new Header({
    children: [new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { after: 0, line: 240 },
      border: { bottom: { style: BorderStyle.SINGLE, size: 2, color: "BBBBBB", space: 4 } },
      children: [new TextRun({ text: "Project Jini — Optimized Build Plan", size: 18, color: "808080", font: { ascii: "Times New Roman", eastAsia: "SimSun" } })],
    })],
  });
}
function pageFooter() {
  return new Footer({
    children: [new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { line: 240 },
      children: [new TextRun({ children: [PageNumber.CURRENT], size: 18, color: "808080", font: { ascii: "Times New Roman" } })],
    })],
  });
}

// ---------------- Content ----------------
const bodyChildren = [];

// ===== 1. Executive Summary =====
bodyChildren.push(h1("1. Executive Summary"));
bodyChildren.push(body(
  `This document reviews the proposed build plan for Jini, a JARVIS-style desktop assistant that appears as a floating genie, speaks Bengali, and controls the PC on voice command, and reorganizes it into a sequenced roadmap (V2). The verdict first: the plan is architecturally sound and roughly eighty percent ready, but as written it will not deliver the smooth, zero-flicker character animation its own architecture promises. The Phase 2 architecture correctly calls for six preloaded animation clips stacked in HTML5 layers with instant CSS opacity switching; the Phase 4 code, however, drives a single video element by jumping its playback position between segments of one file. Seek stalls and loop-boundary overshoot will be visible in every state change and at every idle loop point, which is precisely the stiffness the state machine was designed to remove.`
));
bodyChildren.push(body(
  `The remedy requires no new ideas — it requires re-sequencing. Asset preparation (background removal and slicing into per-state clips) moves from a preparation footnote to a blocking Phase 0. The existing code then runs unchanged as a Phase 1 baseline, so later improvements are measurable against something that works. The smoothness work — the layer-stack overlay, a local wake word, Bengali-capable speech input, conversation memory, and speech caching — becomes a defined Phase 2. Safety and robustness hardening follow in Phase 3, and the original upgrade roadmap (lip sync, screen vision, boot start) is preserved unchanged as Phase 4. Per your instruction, this document changes zero lines of code; every item only names the file and function it will touch, so implementation can start the moment you approve a phase.`
));
bodyChildren.push(body(
  `Three findings deserve attention before anything else. First, background removal must precede everything: the overlay currently displays the raw generated video with its checkerboard backdrop cropped to a circle, and on a transparent window that reads as a visible rectangle rather than a genie floating over the desktop. Second, the speech recognizer is configured for Indian English and therefore cannot transcribe Bengali or Banglish commands, which conflicts directly with the goal of a Bengali-speaking assistant. Third, wake-word detection currently streams audio to a cloud service continuously; only a local wake-word engine can make the "Hey Jini" summon feel instant. Table 1 summarizes the full assessment.`
));
bodyChildren.push(caption("Table 1: Plan review scorecard"));
bodyChildren.push(mkTable(
  ["Assessment area", "Current plan status", "Verdict"],
  [
    ["Six-state animation model (summon, idle, talking, listening, thinking, dismiss)", "Correct model; matches how game characters stay expressive", "Keep as designed"],
    ["Separation of transparent overlay from Python brain", "Correct architecture; the JS state bridge is clean", "Keep as designed"],
    ["Zero-flicker state switching", "Promised by the Phase 2 architecture, not implemented by the Phase 4 code", "Fix in Phase 2"],
    ["Asset pipeline (background removal, slicing)", "Right steps, wrong sequence", "Move to Phase 0"],
    ["Wake-word detection", "Continuous cloud recognition; slow and internet-dependent", "Replace in Phase 2"],
    ["Speech-to-text language", "Indian English only; cannot hear Bengali or Banglish", "Fix in Phase 2"],
    ["PC control tools", "Good coverage of apps, media, keyboard and system shell", "Harden in Phase 3"],
    ["Conversation memory", "Missing; each command is sent without context", "Add in Phase 2"],
    ["Upgrade roadmap (lip sync, screen vision, auto-start)", "The correct three choices, correctly prioritized last", "Keep as Phase 4"],
  ],
  [32, 42, 26]
));

// ===== 2. Review =====
bodyChildren.push(h1("2. Review: Strengths and Critical Gaps"));

bodyChildren.push(h2("2.1 What the Plan Already Gets Right"));
bodyChildren.push(body(
  `The state-machine model is the strongest part of the plan. A single looping clip stops feeling alive within seconds, while six states — SUMMON on the wake word, IDLE_FLOAT between tasks, TALKING while the voice plays, LISTENING while the microphone records, THINKING while the model or a tool runs, and DISMISS on farewell — is exactly how real-time game characters stay expressive. The state list, its triggers, and its visual descriptions need no revision at all.`
));
bodyChildren.push(body(
  `The architecture split is equally right. Rendering belongs in a Chromium-based transparent window (pywebview on the Windows WebView2 engine), because that is what makes CSS crossfades and alpha-channel video possible; the brain belongs in Python, where the voice, AI, and OS-control libraries live, with the state bridge calling the overlay by name. The sequential design also quietly solves a classic failure mode: because jini_speak finishes before the microphone opens, the assistant never hears its own voice and cannot self-trigger. That property is worth preserving deliberately in every later phase. Two smaller ideas deserve credit as well: deriving the dismiss animation by reversing the summon clip guarantees visual symmetry for free, and pinning the neutral 0:05 pose as both the first and last frame of the generated LISTENING and MAGIC clips guarantees those states return to the exact idle pose, making every transition seamless. The voice and brain choices hold up too: the bn-BD neural voice in Edge-TTS gives natural Bengali speech at no cost, and Gemini 2.5 Flash with automatic function calling over the four tool functions is the right model size for command latency.`
));

bodyChildren.push(h2("2.2 Gap 1: Overlay Code Misses the Layer Stack"));
bodyChildren.push(body(
  `The architecture promises six preloaded clips stacked in layers with instant opacity switching; the controller instead jumps the playback position of one video between the 0-4 s, 4-5.8 s, and 6-9.5 s segments of a single file. Two artifacts follow. Seeking stalls: the decoder must land on a keyframe before any frame can appear, so every state change shows a visible freeze, commonly between a tenth and a third of a second. Looping stutters: sub-clip loops are enforced in a timeupdate handler, an event browsers fire only about four times per second, so each idle loop overshoots its boundary by up to a quarter second — a visible hitch every second and a half in the state the assistant spends most of its life in. The fix is already half-written in the plan itself: slice the six states into six files (Phase 0), then rebuild the controller as a stack of six muted video elements crossfaded with CSS opacity, with the idle clip using the native loop attribute so the browser loops it with no script at all. This touches overlay.html only, and only when Phase 2 is approved.`
));

bodyChildren.push(h2("2.3 Gap 2: Background Removal Is a Blocker"));
bodyChildren.push(body(
  `The overlay loads the raw generated video, which still carries the gray-white checkerboard backdrop of the generator, and rounds it off with a circular crop. On a frameless transparent window the result is not a genie floating over your wallpaper but a rounded rectangle of checkerboard hovering near the taskbar. This is the single most damaging visual defect the plan could ship, because it breaks the core illusion in every state at once. Background removal must therefore stop being a preparation footnote and become the first blocking task of the project: strip the backdrop, export with an alpha channel, and verify transparency on a plain browser test page before any assistant code runs. The tools named in the plan (Rembg, CapCut, DaVinci Resolve) are adequate; what changes is only the sequencing, along with the format decision that follows from it — VP9 WebM with alpha, which the Windows WebView engine renders natively.`
));

bodyChildren.push(h2("2.4 Gap 3: Cloud Wake Word Is Too Slow"));
bodyChildren.push(body(
  `The wake loop as written hands every waking moment of microphone audio to a free cloud recognizer and waits for the words "Hey Jini" to appear in a transcript. The consequences compound: detection can only be as fast as the network round trip, typically one to two seconds after you finish speaking, so the summon feels sluggish instead of reflexive; it fails entirely without internet; the free endpoint is rate-limited and unofficial; and any sentence that merely contains the name can summon the genie. A local wake-word engine solves all four problems at once. openWakeWord (open source, trainable on a custom "Hey Jini") or Picovoice Porcupine (free personal tier, custom keyword built in its console) run on the CPU at a few percent load, respond within tens of milliseconds, work offline, and upload nothing. Cloud recognition keeps a role — but only after the wake fires, to transcribe the actual command. This is scheduled as Phase 2.`
));

bodyChildren.push(h2("2.5 Gap 4: Recognition Cannot Hear Bengali"));
bodyChildren.push(body(
  `The command recognizer is configured for Indian English, so it can only return English words. It cannot produce Bengali script, and romanized Bengali (Banglish) comes back mangled — which means most natural commands, such as asking Jini in Bengali to play a song or open Notepad, arrive at the Gemini brain as garbage. Three fixes exist, in ascending quality: set the recognizer language to bn-BD for pure Bengali speech (a one-word change and the biggest single usability gain in the plan); send the recorded audio clip directly to Gemini as multimodal input, which handles Bengali, English, and mixed speech in one call while removing an extra service; or run Whisper locally as an offline fallback. The plan's stated intent — a Bengali-speaking, Banglish-hearing assistant — is only reachable through one of these paths.`
));

bodyChildren.push(h2("2.6 Gap 5: No Conversation Memory"));
bodyChildren.push(body(
  `The brain function sends each command to the model as a standalone string with no history, so a follow-up such as "play another one" or "say that again" has no referent and fails. The fix is small with an outsized effect on how intelligent the assistant feels: keep a rolling history of the last ten turns, append each new command and reply, and pass the whole list with each request while the system prompt stays constant. It also lets earlier tool results carry over, so references to a previous song or a previous answer resolve naturally. Memory belongs in Phase 2 with the rest of the brain work, not later.`
));

bodyChildren.push(h2("2.7 Gap 6: Hardcoded Window Position"));
bodyChildren.push(body(
  `The overlay window is placed at a fixed coordinate that suits exactly one screen. On a small laptop panel it lands mid-screen or partly off-screen; on a high-resolution display it hugs the wrong corner. The fix is to read the screen size at startup, subtract the window dimensions, and anchor the genie bottom-right; adding a drag handle so you can reposition him is a natural companion. This is visible polish rather than a structural flaw, so it is scheduled in Phase 3.`
));

bodyChildren.push(h2("2.8 Gap 7: No Confirmation on Destructive Commands"));
bodyChildren.push(body(
  `The system tool can execute arbitrary PowerShell and trigger shutdown or restart with no confirmation. A mis-heard phrase — "shutdown" inside a song lyric, a video title, or background speech — could kill the machine. The assistant should route destructive-class commands (shutdown, restart, lock, and any raw shell execution) through a confirmation turn: Jini asks in Bengali whether you really want the PC shut down and waits for an explicit yes, with any other answer cancelling. Combined with a tool whitelist and with the API key living only in an environment variable, this closes the plan's only genuinely dangerous path. It is scheduled as the first task of Phase 3.`
));

bodyChildren.push(h2("2.9 Gap 8: Speech Synthesis Cold Start"));
bodyChildren.push(body(
  `The speak function synthesizes the entire audio file before playback begins, and the talking animation starts only after that. The visible result is one to three seconds of a silently gesturing genie after every reply — the opposite of the fluid character the plan promises. Three mitigations, none exotic: pre-generate the greeting at boot so the summon is always instant; cache the handful of stock replies so they play immediately; and keep the thinking animation on screen during synthesis so the wait reads as the genie casting magic rather than the program loading. The latency budget in Chapter 3 sets the target these mitigations must meet.`
));

bodyChildren.push(h2("2.10 Minor Polish Items"));
bodyChildren.push(body(
  `Five smaller items do not deserve gap status but should be captured before they are forgotten. Each is folded into an existing phase rather than given its own.`
));
bodyChildren.push(numItem("minor", `The audio mixer is initialized and released again on every utterance; it should be initialized once at boot. (Phase 2)`));
bodyChildren.push(numItem("minor", `requirements.txt lists package names without versions; pin them so a reinstall in six months does not break the overlay. (Phase 3)`));
bodyChildren.push(numItem("minor", `The API key sits as a placeholder in the source file; it should come from an environment variable only. (Phase 3)`));
bodyChildren.push(numItem("minor", `Wake matching uses loose substrings, so the bare word "jini" anywhere in speech summons the genie; the match list should tighten when the local wake engine arrives. (Phase 2)`));
bodyChildren.push(numItem("minor", `No behavior is defined when the internet is down; the offline fallbacks in Phase 3 cover it. (Phase 3)`));
bodyChildren.push(caption("Table 2: Gap register summary"));
bodyChildren.push(mkTable(
  ["Gap", "One-line summary", "Severity", "Fixed in"],
  [
    ["1", "Single-video seeking breaks state switching and the idle loop", "Critical", "Phase 2"],
    ["2", "Checkerboard background not removed before wiring", "Critical", "Phase 0"],
    ["3", "Cloud wake word adds one to two seconds and needs internet", "High", "Phase 2"],
    ["4", "Indian-English recognizer cannot hear Bengali or Banglish", "High", "Phase 2"],
    ["5", "No conversation memory; follow-up commands fail", "Medium", "Phase 2"],
    ["6", "Overlay position hardcoded to one screen size", "Medium", "Phase 3"],
    ["7", "Destructive commands run without confirmation", "High", "Phase 3"],
    ["8", "Speech synthesis cold start silences the genie for one to three seconds", "Medium", "Phase 2"],
  ],
  [10, 56, 16, 18]
));

// ===== 3. Latency budget =====
bodyChildren.push(h1("3. Smoothness Goals and Latency Budget"));
bodyChildren.push(body(
  `"Efficient and smooth" has to be measurable to be real. The budget below defines a design target for each interaction you actually perceive, and every later phase is judged against it. These are targets to engineer toward, not measurements of the current build. Two principles sit behind the numbers. First, animation must never be the bottleneck: a GPU-side layer crossfade costs effectively nothing, so any visible stutter is an architecture bug, not a performance limit. Second, every wait longer than a few hundred milliseconds must be masked by an on-screen state — the listening aura, the thinking sparkles — so the character is never both silent and still. A genie who pauses visibly while casting is charming; a frozen rectangle is not.`
));
bodyChildren.push(caption("Table 3: Latency budget (design targets)"));
bodyChildren.push(mkTable(
  ["Interaction", "Design target", "Delivered by"],
  [
    ["Wake word spoken to summon animation visible", "500 ms or less", "Local wake-word engine (Phase 2)"],
    ["Any state switch (idle, talking, listening, thinking)", "100 ms or less, zero black frames", "Preloaded layer crossfade (Phase 2)"],
    ["Idle loop seam (hover loop point)", "Imperceptible", "Native loop attribute on idle.webm (Phase 2)"],
    ["Jini stops speaking to microphone open", "300 ms or less", "Sequential loop (already correct)"],
    ["Command spoken to transcript ready", "1.5 s or less", "bn-BD or Gemini audio input (Phase 2)"],
    ["Brain reply to first spoken word", "1.2 s or less", "Greeting pre-generation and reply cache (Phase 2)"],
    ["Full round trip: command spoken to reply finished", "4 s or less", "Combination of the above"],
  ],
  [40, 30, 30]
));
bodyChildren.push(body(
  `Two of these numbers decide whether Jini feels alive. The summon must feel reflexive: half a second reads as instant, while two seconds reads as loading. And state switches must carry no black frames, because a flicker breaks the illusion of a physical character more than any delay does — the eye forgives a slow friend but not a stuttering hologram. Both numbers are direct functions of the Phase 0 asset decision and the Phase 2 layer stack, which is exactly why this roadmap refuses to treat asset preparation as optional polish.`
));

// ===== 4. Roadmap =====
bodyChildren.push(h1("4. Reorganized Roadmap: Phases 0-4"));
bodyChildren.push(body(
  `The reorganization keeps every good idea from the original plan and changes only the order and the definition of done. Each phase below has an objective, a task list, and acceptance criteria; nothing in a later phase starts before the earlier phase's criteria hold. Effort figures are planning estimates for one person working evenings and weekends. Table 4 at the end of the chapter gives the one-page view.`
));
bodyChildren.push(h2("4.1 Phase 0: Asset Pipeline First"));
bodyChildren.push(body(
  `Objective: produce the six state clips as transparent files before any code runs, because both critical visual gaps trace back to assets, not code. This phase touches no existing file; it only creates new ones in the assets folder.`
));
bodyChildren.push(numItem("p0", `Remove the checkerboard background from the ten-second source video, using an auto-subject cutout in a video editor (CapCut or DaVinci Resolve) or by extracting frames, processing them with Rembg, and re-encoding. Keep the original file untouched as the archive.`));
bodyChildren.push(numItem("p0", `Save the clean neutral frame at 0:05 as the base pose image for the generated clips.`));
bodyChildren.push(numItem("p0", `Slice the transparent video with the four FFmpeg commands already written in the plan: summon, idle, talking, and dismiss (the reversed summon).`));
bodyChildren.push(numItem("p0", `Generate the two missing states — LISTENING and THINKING-MAGIC — with an image-to-video service, using the neutral pose as both the first and last frame, per the plan's own prompts.`));
bodyChildren.push(numItem("p0", `Re-encode all six clips as VP9 WebM with an alpha channel, each kept to roughly four seconds or less.`));
bodyChildren.push(numItem("p0", `Verify transparency and loop seams on a plain HTML test page in a browser before wiring anything.`));
bodyChildren.push(body(
  `Acceptance: all six files exist with transparency confirmed over a colored test background; the idle clip loops for thirty seconds with no visible seam; the original video remains untouched. Rough effort: one evening, plus generation time for the two clips.`
));

bodyChildren.push(h2("4.2 Phase 1: Baseline Loop, Code Unchanged"));
bodyChildren.push(body(
  `Objective: prove the pipeline end to end with the current single-video controller, deliberately accepting the seek hitches, so every later improvement has a working baseline to compare against. If you want the interim look to be less jarring you may swap the file at assets/genie.mp4 for the background-removed export under the same filename — a file replacement, not a code change.`
));
bodyChildren.push(numItem("p1", `Confirm the full chain works: wake word, recognition, Gemini reply, one tool of each class (app, YouTube, keyboard and media, system status), and Bengali speech out.`));
bodyChildren.push(numItem("p1", `Drive all six animation states at least once and note which transitions feel worst; those notes become Phase 2 test cases.`));
bodyChildren.push(numItem("p1", `Record a subjective baseline: how long from finishing a command to hearing the reply.`));
bodyChildren.push(body(
  `Acceptance: ten consecutive voice commands complete without restarting the program; all six states observed; the notes written down. Rough effort: one evening.`
));

bodyChildren.push(h2("4.3 Phase 2: The Smoothness Sprint"));
bodyChildren.push(body(
  `Objective: hit every target in the latency budget by removing the four remaining structural causes — single-video seeking, cloud wake latency, the wrong recognition language, and cold speech synthesis. This is the only phase that edits existing files, and only after you approve it.`
));
bodyChildren.push(numItem("p2", `Rebuild overlay.html as a six-layer stack: one muted video element per state at an identical position; switching sets CSS opacity with a 250 ms crossfade; the idle layer uses the native loop attribute; the timeupdate position-jumping logic is deleted entirely.`));
bodyChildren.push(numItem("p2", `Prewarm decoding: on window load, briefly play and immediately pause each layer, so the first real state switch never waits on the decoder.`));
bodyChildren.push(numItem("p2", `Replace the cloud wake loop in jini_assistant.py with a local engine (openWakeWord or Porcupine) trained on "Hey Jini"; recognition handles only the command that follows the wake.`));
bodyChildren.push(numItem("p2", `Fix the recognition language: bn-BD for the quick path, or send the audio clip directly to Gemini as multimodal input (recommended — Bengali, English, and Banglish in one call), with local Whisper as the offline fallback.`));
bodyChildren.push(numItem("p2", `Add a rolling ten-turn conversation history to the brain function so follow-up commands work.`));
bodyChildren.push(numItem("p2", `Pre-generate the greeting at boot, cache the stock replies, and keep the thinking animation on screen during synthesis.`));
bodyChildren.push(numItem("p2", `Instrument each stage (wake, recognition, model, synthesis) with millisecond timings printed to the console, and compare a session's numbers against Table 3.`));
bodyChildren.push(body(
  `Acceptance: zero black frames across a rapid-switching stress test; wake-to-summon at or under half a second in ten stopwatch trials; the Banglish command set (play a song, open Notepad, raise the volume) recognized and executed; a follow-up command answered correctly using context. Rough effort: one focused weekend.`
));

bodyChildren.push(h2("4.4 Phase 3: Robustness and Safety"));
bodyChildren.push(body(
  `Objective: make the assistant safe to leave running and resilient when things fail. Voice is a wonderful interface until it is the only one, so this phase also guarantees non-voice escape hatches.`
));
bodyChildren.push(numItem("p3", `Route destructive commands — shutdown, restart, lock, raw shell — through a spoken confirmation turn with an explicit yes; anything else cancels.`));
bodyChildren.push(numItem("p3", `Compute the overlay position from the detected screen size and add drag-to-move.`));
bodyChildren.push(numItem("p3", `Add a global hotkey (for example Ctrl+Alt+J) to summon or dismiss, and a system tray icon with a quit item.`));
bodyChildren.push(numItem("p3", `Define offline behavior: the wake word keeps working locally, replies fall back to cached speech files or subtitle-only mode, and the model error path produces a polite spoken apology.`));
bodyChildren.push(numItem("p3", `Pin requirements.txt versions and move the API key to an environment variable only.`));
bodyChildren.push(body(
  `Acceptance: a shutdown request asks for confirmation and a refusal cancels cleanly; with the network disconnected the assistant still summons and speaks a graceful fallback; the genie anchors correctly on two different screen resolutions; quitting from the tray leaves no process behind. Rough effort: one weekend, spread across evenings.`
));

bodyChildren.push(h2("4.5 Phase 4: JARVIS+ Upgrades"));
bodyChildren.push(body(
  `Objective: everything in the plan's own upgrade roadmap, unchanged in intent. These items are deliberately last: they amplify a working assistant and are frustrating to build on a broken one.`
));
bodyChildren.push(numItem("p4", `True lip sync: pass each synthesized speech file through Wav2Lip or LivePortrait to drive the talking layer, starting with the cached stock replies where latency is controllable.`));
bodyChildren.push(numItem("p4", `Screen vision: add a tool that captures the screen and sends the image to Gemini with your question, enabling "look at my screen" requests such as reading an error from a code editor.`));
bodyChildren.push(numItem("p4", `Boot start: place a shortcut to a background launcher (pythonw) in the Windows startup folder, per the plan.`));
bodyChildren.push(numItem("p4", `Optionally package with PyInstaller for a one-click executable, with the antivirus caveat noted in Chapter 6.`));
bodyChildren.push(body(
  `Acceptance: a long spoken reply shows mouth movement aligned within roughly a tenth of a second; a "what does this error on my screen mean" question is answered from a real screenshot; after a reboot the assistant starts silently and answers the wake word. Rough effort: one weekend per item, taken in any order after Phase 2.`
));

bodyChildren.push(caption("Table 4: Phase overview"));
bodyChildren.push(mkTable(
  ["Phase", "Focus", "Exit criteria", "Rough effort"],
  [
    ["0", "Transparent asset set", "Alpha verified; seamless idle loop", "One evening"],
    ["1", "Baseline, code untouched", "Ten commands; six states observed", "One evening"],
    ["2", "Smoothness and voice stack", "Latency budget met; zero flicker", "One weekend"],
    ["3", "Safety and resilience", "Confirmations and fallbacks pass", "One weekend"],
    ["4", "Lip sync, vision, auto-start", "Each upgrade's acceptance test", "Per item"],
  ],
  [10, 34, 40, 16]
));

// ===== 5. Assets =====
bodyChildren.push(h1("5. Animation Assets and State Inventory"));
bodyChildren.push(body(
  `The asset set is the project's real dependency: every clip must share one visual identity — the same character, the same lighting, the same edge quality after background removal — and every looping clip must begin and end on frames that match the idle pose. The inventory below maps each of the six states to its source and its preparation step, so Phase 0 can be run as a checklist.`
));
bodyChildren.push(caption("Table 5: Six-state asset inventory"));
bodyChildren.push(mkTable(
  ["State", "Trigger in the final system", "Clip file", "Source", "Preparation"],
  [
    ["SUMMON", "Wake word detected", "summon.webm", "Video 0:00-0:04", "Slice after background removal"],
    ["IDLE_FLOAT", "Waiting between tasks", "idle.webm", "Video 0:04-0:05.8", "Slice; native loop in overlay"],
    ["TALKING", "Speech audio playing", "talking.webm", "Video 0:06-0:09.5", "Slice after background removal"],
    ["LISTENING", "Microphone recording", "listening.webm", "Generated from the 0:05 pose", "Image-to-video, first and last frame pinned"],
    ["THINKING-MAGIC", "Model or tool running", "magic.webm", "Generated from the 0:05 pose", "Image-to-video, first and last frame pinned"],
    ["DISMISS", "Farewell or timeout", "dismiss.webm", "Reversed summon clip", "Reverse with FFmpeg"],
  ],
  [18, 20, 21, 19, 22]
));
bodyChildren.push(body(
  `Four format rules make the layer stack work. Encode everything as VP9 WebM with alpha — the pixel format the Windows WebView engine renders without extra plumbing. Keep every clip short, about four seconds or less, so all six layers preload quickly and a state switch never touches the disk or network. Frame every clip identically so the six layers can be stacked at the same position and scale. And extract the neutral pose once, then reuse it for both generated clips so their first and last frames match the idle pose exactly.`
));
bodyChildren.push(body(
  `Two cautions come from the plan's own tooling. Rembg processes images, not video, so the ten-second clip needs either an editor with an auto subject cutout or a frame-wise pass and re-encode. And image-to-video services drift visually between runs, so generate both missing clips in the same session from the same pinned pose, then review them side by side against the idle clip before accepting either. Keep every intermediate — the alpha export, the pose image, the raw generated clips — in the assets folder, because the Phase 4 lip-sync work will want the clean pose again.`
));

// ===== 6. Risks =====
bodyChildren.push(h1("6. Risk Analysis and Mitigation"));
bodyChildren.push(body(
  `The risks below are the ones with a realistic path to a broken demo day. Each already has a mitigation scheduled inside a phase, so risk handling costs no extra planning — only the discipline of running the mitigations before the risks land.`
));
bodyChildren.push(caption("Table 6: Risk register"));
bodyChildren.push(mkTable(
  ["Risk", "Likelihood", "Impact", "Mitigation"],
  [
    ["Image-to-video generation drifts the character's look between clips", "Medium", "High — states visibly mismatch", "Generate both clips in one session from the same pinned pose; review against the idle clip before accepting"],
    ["Free cloud recognition endpoint is rate-limited or unavailable", "Medium", "Commands fail at the worst moment", "bn-BD quick path for the MVP only; move command recognition to Gemini audio or local Whisper in Phase 2"],
    ["Edge-TTS is an unofficial endpoint and may change", "Low", "Jini goes mute", "Cache stock replies as files at build time; subtitle-only fallback mode"],
    ["VP9-alpha playback unsupported on some GPU or driver setups", "Low", "Black boxes instead of a genie", "Verify in the Phase 0 browser test before building anything else; fallback is an alpha-capable image sequence or runtime keying"],
    ["Microphone hears Jini or media audio and self-triggers", "Low", "Summon loops or false commands", "Sequential listen-after-speak design already blocks the main path; keep the wake listener closed during playback; wired audio during testing"],
    ["PyInstaller executables trip antivirus", "Medium", "Auto-start flagged or quarantined", "Prefer the pythonw startup-shortcut route for auto-start; package only if distribution demands it"],
    ["Wake word false-triggers from music or conversation", "Medium", "Genie pops up uninvited", "Local engine with tunable sensitivity; require the full phrase; hotkey dismiss arrives in Phase 3"],
  ],
  [33, 15, 19, 33]
));
bodyChildren.push(body(
  `The two structural bets are the unofficial cloud voice services, recognition and synthesis: both are free, and both can change without notice. That is why every voice path in this roadmap has a named fallback rather than a shrug — a local wake word always, Gemini audio or Whisper for recognition, cached files for synthesis. A hobby assistant that degrades to subtitles when the internet flakes is still charming. One that silently dies is not.`
));

// ===== 7. Testing =====
bodyChildren.push(h1("7. Testing and Acceptance Checklist"));
bodyChildren.push(body(
  `Each phase closes with its tests, not with a feeling. Run them in order — do not start Phase 2 work until Phase 0 passes, and do not call Phase 2 done until the stopwatch says so. The checklist doubles as the demo script for showing Jini off, which is the point of building him.`
));
bodyChildren.push(caption("Table 7: Acceptance tests by phase"));
bodyChildren.push(mkTable(
  ["Phase", "Test", "Pass criterion"],
  [
    ["0", "Transparent clip over a colored test page", "No checkerboard, no black rectangle, clean edges"],
    ["0", "Idle clip loop watch, thirty seconds", "No visible seam or jump at the loop point"],
    ["1", "Ten consecutive voice commands across all tool classes", "All complete without restarting the program"],
    ["1", "Trigger all six states manually", "Each state plays at least once"],
    ["2", "Rapid state-switch stress (alternate talk, listen, think)", "Zero black frames or freezes"],
    ["2", "Wake-to-summon stopwatch, ten trials", "Half a second or less, every trial"],
    ["2", "Banglish command set: play a song, open Notepad, raise the volume", "Recognized and executed"],
    ["2", "Follow-up command: play another one", "Answered using prior context"],
    ["3", "Request a shutdown", "Asks for confirmation; a refusal cancels cleanly"],
    ["3", "Disconnect the network", "Wake still works; spoken fallback plays; no crash"],
    ["3", "Two resolutions and 125-150% display scaling", "Correct corner anchoring on both"],
    ["4", "Reboot with the startup shortcut enabled", "Assistant running silently; wake word answers"],
  ],
  [10, 48, 42]
));
bodyChildren.push(body(
  `Wherever a number appears, measure it: the stopwatch and the black-frame count are the difference between feeling smooth and being smooth. Keep a short results note per phase; when something fails, the failure goes onto the next phase's fix list in writing rather than being re-argued from memory a week later.`
));

// ===== 8. Scope =====
bodyChildren.push(h1("8. Scope, Code Freeze, and Next Steps"));
bodyChildren.push(h2("8.1 Code Freeze: Nothing Changes Today"));
bodyChildren.push(body(
  `Per your instruction, this review changes zero lines of code; it only reorganizes the plan and names what each phase will touch when you approve it. The breakdown is deliberately narrow. Phase 0 and Phase 4 add files — clips, generated assets, a startup shortcut — and modify nothing existing. Phase 2 edits two files: overlay.html (the six-layer stack with prewarming) and jini_assistant.py (the local wake engine, the recognition path, the conversation history, speech caching, and instrumentation). Phase 3 edits jini_assistant.py again (the confirmation gate, dynamic positioning, hotkey, tray, fallbacks) plus requirements.txt (version pinning). The system prompt, the four tool functions, the character's name, and his voice are untouched by every phase — nothing in this roadmap asks Jini to become a different character.`
));
bodyChildren.push(h2("8.2 Next Steps That Need No Code"));
bodyChildren.push(body(
  `Everything below can start today without writing a single line, and finishing it completes Phase 0 outright.`
));
bodyChildren.push(numItem("today", `Choose the background-removal route — an editor auto-cutout is the fastest for a ten-second clip — and produce the alpha export.`));
bodyChildren.push(numItem("today", `Run the plan's four existing FFmpeg slicing commands against that export to produce summon, idle, talking, and dismiss.`));
bodyChildren.push(numItem("today", `Extract the 0:05 pose and generate the two missing clips in one session, then eyeball them against the idle clip.`));
bodyChildren.push(numItem("today", `Open a test page in a browser and confirm transparency plus the thirty-second loop watch — Phase 0 done.`));
bodyChildren.push(numItem("today", `Say which phase to start coding, and the corresponding edits will be produced for your review before anything is applied.`));
bodyChildren.push(body(
  `The plan you have is not wrong — it is the right architecture described in the wrong order. Re-sequenced, the same ideas produce the assistant the original description promised: a genie who appears in half a second, never flickers, hears Bengali and Banglish, remembers the last thing said, and asks before doing anything dangerous to the machine.`
));

// ---------------- Numbering config ----------------
const numberingConfig = ["p0", "p1", "p2", "p3", "p4", "minor", "today"].map(ref => ({
  reference: ref,
  levels: [{
    level: 0,
    format: LevelFormat.DECIMAL,
    text: "%1.",
    alignment: AlignmentType.LEFT,
    style: { paragraph: { indent: { left: 720, hanging: 360 } } },
  }],
}));

// ---------------- Document assembly ----------------
const doc = new Document({
  creator: "Project Jini",
  title: "Project Jini: Optimized Build Plan",
  styles: {
    default: {
      document: {
        run: { font: { ascii: "Times New Roman", eastAsia: "SimSun" }, size: 24, color: "000000" },
        paragraph: { spacing: { line: 312 } },
      },
      heading1: {
        run: { font: { ascii: "Times New Roman", eastAsia: "SimHei" }, size: 32, bold: true, color: PAL.ink },
        paragraph: { spacing: { before: 400, after: 200, line: 312 }, outlineLevel: 0 },
      },
      heading2: {
        run: { font: { ascii: "Times New Roman", eastAsia: "SimHei" }, size: 28, bold: true, color: PAL.ink },
        paragraph: { spacing: { before: 280, after: 140, line: 312 }, outlineLevel: 1 },
      },
    },
  },
  numbering: { config: numberingConfig },
  sections: [
    // Section 1: Cover — margin 0, no header/footer, no page numbers
    {
      properties: {
        page: {
          size: { width: 11906, height: 16838 },
          margin: { top: 0, bottom: 0, left: 0, right: 0 },
        },
      },
      children: buildCoverR1({
        title: "Project Jini: Optimized Build Plan",
        subtitle: "A JARVIS-Style Desktop Assistant — Plan Review and Smoothness Roadmap",
        englishLabel: "DESKTOP AI ASSISTANT",
        metaLines: [
          "Scope: Overlay animation, voice stack, PC control, upgrade roadmap",
          "Basis: Review of the six-state plan and the current assistant code",
          "Version: V2 — reorganized and sequenced",
          "Prepared: 6 November 2026",
        ],
        footerLeft: "Project Jini",
        footerRight: "Personal AI Assistant Program",
        palette: PAL,
      }),
    },
    // Section 2: Front matter (TOC) — Roman numerals
    {
      properties: {
        type: SectionType.NEXT_PAGE,
        page: {
          size: { width: 11906, height: 16838 },
          margin: { top: 1440, bottom: 1440, left: 1701, right: 1417 },
          pageNumbers: { start: 1, formatType: NumberFormat.UPPER_ROMAN },
        },
      },
      headers: { default: pageHeader() },
      footers: { default: pageFooter() },
      children: [
        new Paragraph({
          alignment: AlignmentType.CENTER,
          spacing: { before: 480, after: 360 },
          children: [new TextRun({ text: "Table of Contents", bold: true, size: 32, font: { ascii: "Times New Roman", eastAsia: "SimHei" }, color: PAL.ink })],
        }),
        new TableOfContents("Table of Contents", { hyperlink: true, headingStyleRange: "1-3" }),
        new Paragraph({
          spacing: { before: 200 },
          children: [new TextRun({
            text: `Note: This Table of Contents is generated via field codes. To ensure page number accuracy after editing, please right-click the TOC and select "Update Field".`,
            italics: true, size: 18, color: "888888", font: { ascii: "Times New Roman", eastAsia: "SimSun" },
          })],
        }),
      ],
    },
    // Section 3: Body — Arabic numerals restarting at 1
    {
      properties: {
        type: SectionType.NEXT_PAGE,
        page: {
          size: { width: 11906, height: 16838 },
          margin: { top: 1440, bottom: 1440, left: 1701, right: 1417 },
          pageNumbers: { start: 1, formatType: NumberFormat.DECIMAL },
        },
      },
      headers: { default: pageHeader() },
      footers: { default: pageFooter() },
      children: bodyChildren,
    },
  ],
});

Packer.toBuffer(doc).then(buf => {
  const out = "/home/z/my-project/download/Project_Jini_Optimized_Build_Plan.docx";
  fs.writeFileSync(out, buf);
  console.log("WROTE", out, buf.length, "bytes");
});
