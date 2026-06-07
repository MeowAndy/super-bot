"""Chinese Web dashboard for the local super-bot control server."""

from __future__ import annotations


def render_dashboard_html(default_onebot_ws_port: int, default_onebot_ws_path: str) -> str:
    default_onebot_url = f"ws://127.0.0.1:{default_onebot_ws_port}{default_onebot_ws_path}"
    return """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>SuperBot 控制台</title>
  <style>
    :root {
      color-scheme: light;
      --ink: #20242a;
      --muted: #667085;
      --line: #d7dbe3;
      --line-soft: #eceff3;
      --page: #f4f6f8;
      --panel: #ffffff;
      --panel-soft: #fbfaf7;
      --rail: #111827;
      --rail-soft: #1f2937;
      --rail-muted: #a7b0bf;
      --accent: #0f766e;
      --accent-ink: #0b4f4a;
      --accent-soft: #dff5f1;
      --blue: #2563eb;
      --blue-soft: #e8f0ff;
      --warning: #b7791f;
      --warning-soft: #fff5da;
      --danger: #b42318;
      --danger-soft: #fff1ed;
      --ok: #16794f;
      --radius: 8px;
      --shadow: 0 10px 24px rgba(32, 36, 42, 0.06);
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; max-width: 100%; overflow-x: hidden; }
    body {
      margin: 0;
      color: var(--ink);
      background:
        linear-gradient(90deg, rgba(15, 118, 110, 0.04) 1px, transparent 1px),
        linear-gradient(180deg, rgba(37, 99, 235, 0.035) 1px, transparent 1px),
        var(--page);
      background-size: 36px 36px;
      font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", Arial, sans-serif;
      line-height: 1.5;
      max-width: 100%;
      overflow-x: hidden;
    }
    button, input, select, textarea { font: inherit; }
    button {
      min-height: 34px;
      border: 1px solid #b9c2cc;
      border-radius: 6px;
      background: #ffffff;
      color: var(--ink);
      padding: 7px 12px;
      cursor: pointer;
      white-space: nowrap;
      transition: transform 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease;
    }
    button.primary { background: var(--accent); border-color: var(--accent); color: #ffffff; }
    button.subtle { background: #f7f9fb; }
    button:hover { transform: translateY(-1px); box-shadow: 0 8px 18px rgba(17, 24, 39, 0.08); }
    button:disabled { cursor: wait; opacity: 0.62; }
    input, select, textarea {
      min-height: 34px;
      border: 1px solid #b9c2cc;
      border-radius: 6px;
      background: #ffffff;
      color: var(--ink);
      padding: 7px 10px;
    }
    input[readonly] { background: #f7f8fa; }
    textarea { min-height: 84px; resize: vertical; width: 100%; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { border-bottom: 1px solid var(--line-soft); padding: 9px 8px; text-align: left; vertical-align: middle; }
    th { color: #596170; font-weight: 700; white-space: nowrap; background: #fbfcfd; }
    td { overflow-wrap: anywhere; }
    code { font-family: Consolas, "Courier New", monospace; font-size: 12px; }
    pre {
      max-height: 260px;
      overflow: auto;
      margin: 12px 0 0;
      border-radius: 6px;
      background: #1f242b;
      color: #f4f7fb;
      padding: 12px;
      font-size: 12px;
    }
    .console-shell {
      min-height: 100dvh;
      display: grid;
      grid-template-columns: 248px minmax(0, 1fr);
      min-width: 0;
    }
    .side-rail {
      position: sticky;
      top: 0;
      height: 100dvh;
      overflow: auto;
      background: linear-gradient(180deg, var(--rail), #17221f 100%);
      color: #ffffff;
      padding: 18px 14px;
      border-right: 1px solid rgba(255, 255, 255, 0.08);
    }
    .rail-brand {
      border: 1px solid rgba(255, 255, 255, 0.12);
      border-radius: var(--radius);
      padding: 12px;
      background: rgba(255, 255, 255, 0.05);
    }
    .rail-mark {
      display: inline-grid;
      place-items: center;
      width: 34px;
      height: 34px;
      border-radius: 8px;
      background: #dff5f1;
      color: var(--accent-ink);
      font-weight: 900;
      margin-bottom: 10px;
    }
    .rail-title { margin: 0; font-size: 18px; font-weight: 800; }
    .rail-subtitle { margin: 4px 0 0; color: var(--rail-muted); font-size: 12px; }
    .rail-nav { display: grid; gap: 6px; margin-top: 16px; }
    .rail-nav a {
      color: #eef5f4;
      text-decoration: none;
      border-radius: 8px;
      padding: 9px 10px;
      font-size: 13px;
      border: 1px solid transparent;
    }
    .rail-nav a:hover {
      background: rgba(255, 255, 255, 0.08);
      border-color: rgba(255, 255, 255, 0.12);
    }
    .rail-note {
      margin-top: 16px;
      color: var(--rail-muted);
      font-size: 12px;
      border-top: 1px solid rgba(255, 255, 255, 0.12);
      padding-top: 13px;
    }
    .workspace, .topbar-inner, main, section { min-width: 0; }
    .topbar {
      background: rgba(255, 255, 255, 0.92);
      backdrop-filter: blur(10px);
      color: var(--ink);
      padding: 18px 28px;
      border-bottom: 1px solid var(--line);
    }
    .topbar-inner {
      max-width: 1380px;
      margin: 0 auto;
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto auto;
      gap: 20px;
      align-items: center;
    }
    .brand p { margin: 4px 0 0; color: var(--muted); font-size: 14px; }
    .eyebrow { margin: 0 0 4px; color: var(--accent); font-size: 12px; font-weight: 700; letter-spacing: 0; }
    .topbar-status {
      display: grid;
      gap: 3px;
      min-width: 210px;
      border: 1px solid var(--line-soft);
      border-radius: var(--radius);
      padding: 9px 11px;
      background: #f8fbfa;
      font-size: 12px;
    }
    .topbar-status span { color: var(--muted); }
    .topbar-status strong { font-family: Consolas, "Courier New", monospace; font-size: 13px; overflow-wrap: anywhere; }
    h1, h2, h3 { margin: 0; letter-spacing: 0; }
    h1 { font-size: 26px; line-height: 1.2; }
    h2 { font-size: 17px; }
    h3 { font-size: 14px; }
    main {
      width: min(1380px, calc(100% - 32px));
      margin: 0 auto;
      padding: 18px 0 28px;
      display: grid;
      gap: 16px;
    }
    section {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: var(--radius);
      box-shadow: 0 1px 0 rgba(17, 24, 39, 0.02);
      padding: 16px;
    }
    form { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .auth-form { justify-content: flex-end; }
    .auth-form input { min-width: 230px; }
    .notice {
      display: none;
      border: 1px solid #92b6c7;
      background: #edf8fb;
      border-radius: 8px;
      padding: 11px 13px;
      font-size: 13px;
    }
    .notice[data-state="ok"], .notice[data-state="error"] { display: block; }
    .notice[data-state="error"] { border-color: #e7a08d; background: var(--danger-soft); color: var(--danger); }
    .section-error {
      border: 1px solid #e7a08d;
      border-radius: 8px;
      background: var(--danger-soft);
      color: var(--danger);
      padding: 10px 12px;
      font-size: 13px;
    }
    .section-error strong {
      display: block;
      margin-bottom: 3px;
      color: var(--danger);
    }
    .hero {
      display: grid;
      grid-template-columns: minmax(0, 1.08fr) minmax(360px, 0.92fr);
      gap: 16px;
      align-items: stretch;
    }
    .status-panel {
      border-left: 5px solid var(--accent);
      background:
        linear-gradient(135deg, rgba(15, 118, 110, 0.08), transparent 42%),
        #ffffff;
    }
    .section-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 12px;
    }
    .section-help { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
    .metrics {
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 0;
      overflow: hidden;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #fbfcfd;
    }
    .metric {
      min-height: 76px;
      border-right: 1px solid var(--line-soft);
      border-bottom: 1px solid var(--line-soft);
      background: transparent;
      padding: 11px;
    }
    .metric:nth-child(5n) { border-right: 0; }
    .metric span { display: block; color: var(--muted); font-size: 12px; margin-bottom: 6px; }
    .metric strong { display: block; font-size: 19px; overflow-wrap: anywhere; }
    .metric small { display: block; margin-top: 4px; color: var(--muted); font-size: 12px; }
    .production-overview {
      margin-top: 12px;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #fbfcfd;
      overflow: hidden;
    }
    .production-overview-head {
      display: grid;
      grid-template-columns: minmax(0, 180px) minmax(0, 1fr) auto;
      gap: 12px;
      align-items: center;
      padding: 12px;
      border-bottom: 1px solid var(--line-soft);
    }
    .production-score span,
    .production-next span {
      display: block;
      color: var(--muted);
      font-size: 12px;
      margin-bottom: 5px;
    }
    .production-score strong { display: block; font-size: 30px; line-height: 1; }
    .production-score small,
    .production-next p {
      display: block;
      margin: 5px 0 0;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.5;
    }
    .production-next strong { display: block; font-size: 15px; }
    .production-action {
      justify-self: end;
      white-space: nowrap;
      color: #ffffff;
      background: var(--accent);
      border: 1px solid var(--accent);
      border-radius: 8px;
      padding: 8px 10px;
      text-decoration: none;
      font-size: 12px;
      font-weight: 800;
    }
    .production-action:hover { background: var(--accent-ink); }
    .production-stage-list {
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 0;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .production-stage-list li {
      min-height: 72px;
      border-right: 1px solid var(--line-soft);
      padding: 10px 11px;
    }
    .production-stage-list li:last-child { border-right: 0; }
    .production-stage-list a { display: block; color: inherit; text-decoration: none; }
    .production-stage-list strong { display: block; margin-top: 5px; font-size: 13px; }
    .production-stage-list small {
      display: block;
      margin-top: 4px;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.4;
    }
    .endpoint { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; margin-top: 12px; }
    .endpoint input { width: 100%; font-family: Consolas, "Courier New", monospace; }
    .guide-panel { background: linear-gradient(180deg, #fffefd, #f8fbfa); }
    .guide-list {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px 16px;
      margin: 12px 0 0;
      padding: 0;
      list-style: none;
    }
    .guide-list li {
      position: relative;
      padding-left: 32px;
      color: #38404a;
      font-size: 13px;
    }
    .guide-list span {
      position: absolute;
      left: 0;
      top: 0;
      display: inline-grid;
      place-items: center;
      width: 22px;
      height: 22px;
      border-radius: 50%;
      background: var(--accent-soft);
      color: var(--accent-ink);
      font-weight: 700;
      font-size: 12px;
    }
    .compare-box {
      margin-top: 12px;
      border: 1px solid #ead9ad;
      border-radius: 8px;
      background: var(--warning-soft);
      padding: 10px 12px;
      font-size: 13px;
      color: #5d4618;
    }
    .nav-row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
    .nav-row a {
      color: var(--accent-ink);
      background: var(--accent-soft);
      border-radius: 999px;
      padding: 5px 10px;
      text-decoration: none;
      font-size: 12px;
      font-weight: 700;
    }
    .llm-panel {
      border-left: 5px solid var(--blue);
      background:
        linear-gradient(135deg, rgba(37, 99, 235, 0.08), transparent 38%),
        linear-gradient(180deg, #ffffff, #f8fbff);
    }
    .onebot-guide-panel {
      border-left: 5px solid #0f766e;
      background:
        linear-gradient(135deg, rgba(15, 118, 110, 0.09), transparent 38%),
        linear-gradient(180deg, #ffffff, #f7fbfa);
    }
    .scanner-guide-panel {
      border-left: 5px solid #7c3aed;
      background:
        linear-gradient(135deg, rgba(124, 58, 237, 0.08), transparent 38%),
        linear-gradient(180deg, #ffffff, #fbf8ff);
    }
    .capability-guide-panel {
      border-left: 5px solid #7c3aed;
      background:
        linear-gradient(135deg, rgba(124, 58, 237, 0.07), transparent 40%),
        linear-gradient(180deg, #ffffff, #fbf8ff);
    }
    .policy-guide-panel {
      border-left: 5px solid #0f766e;
      background:
        linear-gradient(135deg, rgba(15, 118, 110, 0.08), transparent 40%),
        linear-gradient(180deg, #ffffff, #f7fbfa);
    }
    .production-start-panel {
      border-left: 5px solid #2563eb;
      background:
        linear-gradient(135deg, rgba(37, 99, 235, 0.10), transparent 40%),
        linear-gradient(180deg, #ffffff, #f7fbff);
    }
    .acceptance-panel {
      border-left: 5px solid var(--warning);
      background:
        linear-gradient(135deg, rgba(183, 121, 31, 0.09), transparent 40%),
        linear-gradient(180deg, #ffffff, #fffdf7);
    }
    .onebot-guide-layout {
      display: grid;
      grid-template-columns: minmax(0, 0.92fr) minmax(360px, 1.08fr);
      gap: 14px;
      align-items: start;
    }
    .scanner-guide-layout {
      display: grid;
      grid-template-columns: minmax(0, 1.1fr) minmax(320px, 0.9fr);
      gap: 14px;
      align-items: start;
      margin-top: 12px;
    }
    .production-start-grid {
      display: grid;
      grid-template-columns: minmax(0, 0.95fr) minmax(360px, 1.05fr);
      gap: 14px;
      align-items: start;
      margin-top: 12px;
    }
    .action-center-panel {
      border-left: 5px solid var(--accent);
      background:
        linear-gradient(135deg, rgba(15, 118, 110, 0.10), transparent 42%),
        linear-gradient(180deg, #ffffff, #f7fbfa);
    }
    .action-center-layout {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(360px, 0.82fr);
      gap: 14px;
      align-items: start;
      margin-top: 12px;
    }
    .action-list {
      display: grid;
      gap: 9px;
      margin: 0;
      padding: 0;
      list-style: none;
      counter-reset: action-step;
    }
    .action-list li {
      counter-increment: action-step;
      position: relative;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #ffffff;
      padding: 11px 12px 11px 48px;
    }
    .action-list li::before {
      content: counter(action-step);
      position: absolute;
      left: 12px;
      top: 12px;
      display: inline-grid;
      place-items: center;
      width: 24px;
      height: 24px;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--accent-ink);
      font-weight: 900;
      font-size: 12px;
    }
    .action-list strong { display: block; margin: 6px 0 3px; font-size: 14px; }
    .action-list p { margin: 0; color: var(--muted); font-size: 12px; }
    .action-meta {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      align-items: center;
    }
    .action-context {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 8px;
    }
    .action-context span {
      border: 1px solid var(--line-soft);
      border-radius: 999px;
      padding: 3px 8px;
      color: #4b5563;
      background: #f8fafc;
      font-size: 12px;
    }
    .action-link {
      display: inline-flex;
      align-items: center;
      min-height: 28px;
      margin-top: 9px;
      border-radius: 6px;
      padding: 5px 9px;
      background: var(--accent);
      color: #ffffff;
      text-decoration: none;
      font-weight: 800;
      font-size: 12px;
    }
    .action-link:hover { background: var(--accent-ink); }
    .action-command-list {
      display: grid;
      gap: 9px;
    }
    .action-command {
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #ffffff;
      padding: 10px;
    }
    .action-command-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 6px;
    }
    .action-command-label {
      color: var(--muted);
      font-size: 12px;
    }
    .action-command code {
      display: block;
      overflow-wrap: anywhere;
      white-space: normal;
      color: #111827;
    }
    .action-command pre {
      max-height: 220px;
      margin: 0;
      overflow: auto;
      white-space: pre-wrap;
      background: #0f172a;
      color: #e5edf9;
      border-radius: 6px;
      padding: 8px;
      font-size: 12px;
    }
    .readiness-gap-card {
      display: grid;
      gap: 8px;
      margin-top: 12px;
      border: 1px solid rgba(183, 121, 31, 0.28);
      border-radius: 8px;
      background: rgba(255, 250, 237, 0.82);
      padding: 10px;
    }
    .readiness-gap-card[data-state="ok"] {
      border-color: rgba(15, 118, 110, 0.22);
      background: rgba(240, 253, 250, 0.72);
    }
    .readiness-gap-head {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
    }
    .readiness-gap-head strong { font-size: 13px; }
    .readiness-gap-head p {
      flex-basis: 100%;
      margin: 0;
      color: var(--muted);
      font-size: 12px;
    }
    .readiness-gap-list {
      display: grid;
      gap: 7px;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .readiness-gap-list li {
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #ffffff;
      padding: 8px 9px;
    }
    .readiness-gap-list strong {
      display: block;
      margin-bottom: 3px;
      font-size: 13px;
    }
    .readiness-gap-list p {
      margin: 0;
      color: var(--muted);
      font-size: 12px;
    }
    .copy-command {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 28px;
      border: 1px solid var(--line-soft);
      border-radius: 6px;
      padding: 4px 9px;
      background: #f8fafc;
      color: #111827;
      font-size: 12px;
      font-weight: 800;
      white-space: nowrap;
      cursor: pointer;
    }
    .copy-command:hover {
      border-color: rgba(15, 118, 110, 0.35);
      background: #eef7f6;
      color: var(--accent-ink);
    }
    .copy-command:active { transform: translateY(1px); }
    .policy-guide-layout {
      display: grid;
      grid-template-columns: minmax(0, 0.95fr) minmax(340px, 1.05fr);
      gap: 14px;
      align-items: start;
      margin-top: 12px;
    }
    .capability-guide-layout {
      display: grid;
      grid-template-columns: minmax(0, 0.9fr) minmax(380px, 1.1fr);
      gap: 14px;
      align-items: start;
      margin-top: 12px;
    }
    .recommendation-list {
      display: grid;
      gap: 8px;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .recommendation-list li {
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: rgba(255, 255, 255, 0.86);
      padding: 10px;
    }
    .recommendation-list strong {
      display: block;
      overflow-wrap: anywhere;
    }
    .recommendation-meta {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      margin: 7px 0;
    }
    .command-stack {
      display: grid;
      gap: 10px;
    }
    .command-block {
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: rgba(255, 255, 255, 0.86);
      padding: 10px;
    }
    .command-block h3 {
      margin-bottom: 6px;
      display: flex;
      justify-content: space-between;
      gap: 10px;
      align-items: center;
    }
    .command-block pre {
      max-height: 150px;
      margin-top: 6px;
      background: #0f172a;
      color: #e5edf9;
    }
    .startup-next-steps {
      margin: 12px 0 0;
      padding-left: 18px;
      color: var(--text);
    }
    .startup-next-steps li { margin: 7px 0; color: var(--muted); }
    .onebot-settings {
      display: grid;
      gap: 8px;
      margin: 12px 0 0;
    }
    .onebot-setting {
      display: grid;
      grid-template-columns: 110px minmax(0, 1fr);
      gap: 10px;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #ffffff;
      padding: 9px 10px;
      font-size: 13px;
    }
    .onebot-setting span { color: var(--muted); }
    .onebot-setting strong, .onebot-setting code { overflow-wrap: anywhere; }
    .scanner-guide-table code {
      display: inline-block;
      max-width: 460px;
      overflow-wrap: anywhere;
      white-space: normal;
    }
    .acceptance-layout {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(340px, 0.9fr);
      gap: 14px;
      align-items: start;
    }
    .acceptance-copy {
      margin: 0 0 12px;
      border-left: 3px solid var(--warning);
      padding: 8px 10px;
      color: #4c3b16;
      background: rgba(255, 245, 218, 0.72);
      font-size: 13px;
    }
    .acceptance-evidence-form {
      display: grid;
      grid-template-columns: minmax(220px, 1.3fr) minmax(140px, 0.65fr) minmax(140px, 0.65fr);
      gap: 10px;
      align-items: end;
      margin: 12px 0;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: rgba(255, 255, 255, 0.82);
      padding: 11px;
    }
    .acceptance-evidence-form .wide { grid-column: span 2; }
    .acceptance-evidence-form .form-actions {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
      grid-column: 1 / -1;
    }
    .acceptance-evidence-note {
      margin: 0;
      color: var(--muted);
      font-size: 12px;
    }
    .acceptance-list {
      display: grid;
      gap: 8px;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .acceptance-list li {
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #ffffff;
      padding: 10px;
    }
    .acceptance-list strong { display: block; font-size: 13px; margin-bottom: 3px; }
    .acceptance-list p { margin: 0; color: var(--muted); font-size: 12px; }
    .acceptance-actions {
      display: grid;
      gap: 8px;
    }
    .artifact-panel {
      border-left: 5px solid #374151;
      background:
        linear-gradient(135deg, rgba(55, 65, 81, 0.08), transparent 38%),
        linear-gradient(180deg, #ffffff, #f7f8fb);
    }
    .artifact-layout {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 14px;
      align-items: start;
      margin-top: 12px;
    }
    .artifact-table td:first-child {
      font-weight: 700;
      color: #2f3746;
    }
    .artifact-table code {
      display: inline-block;
      max-width: 420px;
      overflow-wrap: anywhere;
      white-space: normal;
    }
    .artifact-preview-note {
      margin: 10px 0 0;
      color: var(--muted);
      font-size: 12px;
    }
    .technical-detail {
      margin-top: 10px;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #ffffff;
      overflow: hidden;
    }
    .technical-detail summary {
      cursor: pointer;
      padding: 9px 11px;
      background: #f8fafc;
      color: var(--muted);
      font-size: 12px;
      font-weight: 800;
    }
    .technical-detail[open] summary { border-bottom: 1px solid var(--line-soft); }
    .technical-detail pre {
      margin: 0;
      border-radius: 0;
      max-height: 220px;
    }
    .llm-kicker {
      display: inline-flex;
      align-items: center;
      min-height: 24px;
      border-radius: 999px;
      padding: 3px 9px;
      background: var(--blue-soft);
      color: #1d4ed8;
      font-size: 12px;
      font-weight: 700;
      margin-bottom: 8px;
    }
    .provider-help {
      margin: 0 0 12px;
      border-left: 3px solid var(--blue);
      padding: 8px 10px;
      color: #334155;
      background: rgba(232, 240, 255, 0.65);
      font-size: 13px;
    }
    .llm-form {
      display: grid;
      grid-template-columns: minmax(150px, 0.8fr) minmax(220px, 1.2fr) minmax(170px, 0.9fr) minmax(130px, 0.5fr);
      gap: 10px;
      align-items: end;
      width: 100%;
    }
    .llm-form .field { min-width: 0; }
    .llm-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .provider-summary {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 0;
      overflow: hidden;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #fbfcfd;
      margin-bottom: 12px;
    }
    .provider-item {
      min-height: 66px;
      border-right: 1px solid var(--line-soft);
      padding: 10px 11px;
    }
    .provider-item:last-child { border-right: 0; }
    .provider-item span { display: block; color: var(--muted); font-size: 12px; margin-bottom: 5px; }
    .provider-item strong { display: block; font-size: 15px; overflow-wrap: anywhere; }
    .result-strip {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 1px;
      overflow: hidden;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: var(--line-soft);
      margin-top: 12px;
    }
    .result-strip div {
      min-height: 60px;
      border-right: 0;
      background: #ffffff;
      padding: 9px 10px;
    }
    .result-strip div:last-child { border-right: 0; }
    .result-strip span { display: block; color: var(--muted); font-size: 12px; margin-bottom: 4px; }
    .result-strip strong { display: block; font-size: 14px; overflow-wrap: anywhere; }
    .grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; }
    .wide-grid { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 0.9fr); gap: 16px; }
    .toolbar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .toolbar input[type="search"] { min-width: 210px; }
    .checkbox { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); font-size: 13px; }
    .actions { display: flex; gap: 6px; flex-wrap: wrap; }
    .muted { color: var(--muted); }
    .pill {
      display: inline-flex;
      align-items: center;
      border-radius: 999px;
      padding: 3px 9px;
      font-size: 12px;
      font-weight: 700;
      background: var(--accent-soft);
      color: var(--accent-ink);
      white-space: nowrap;
    }
    .pill.off { background: #f0f2f4; color: #68707d; }
    .pill.warn { background: var(--warning-soft); color: #7c5310; }
    .pill.error { background: var(--danger-soft); color: var(--danger); }
    .table-wrap { overflow-x: auto; border: 1px solid var(--line-soft); border-radius: 8px; }
    .table-wrap table { min-width: 760px; }
    .policy-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px; width: 100%; }
    .field { display: grid; gap: 5px; }
    .field label { color: var(--muted); font-size: 12px; }
    .field input, .field select { width: 100%; }
    .full { grid-column: 1 / -1; }
    @media (max-width: 1100px) {
      .console-shell { grid-template-columns: 1fr; }
      .side-rail {
        position: static;
        height: auto;
        display: grid;
        grid-template-columns: minmax(180px, 0.6fr) minmax(0, 1.4fr);
        gap: 12px;
      }
      .rail-nav { grid-template-columns: repeat(4, minmax(0, 1fr)); margin-top: 0; }
      .rail-note { display: none; }
      .hero, .grid, .wide-grid, .policy-grid { grid-template-columns: 1fr; }
      .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .metric:nth-child(5n) { border-right: 1px solid var(--line-soft); }
      .metric:nth-child(2n) { border-right: 0; }
      .guide-list { grid-template-columns: 1fr; }
      .onebot-guide-layout, .scanner-guide-layout, .production-start-grid, .action-center-layout, .policy-guide-layout, .capability-guide-layout, .acceptance-layout, .artifact-layout { grid-template-columns: 1fr; }
      .acceptance-evidence-form { grid-template-columns: 1fr 1fr; }
      .acceptance-evidence-form .wide { grid-column: 1 / -1; }
      .llm-form, .provider-summary, .result-strip { grid-template-columns: 1fr 1fr; }
      .provider-item:nth-child(2n) { border-right: 0; }
      .result-strip div:nth-child(2n) { border-right: 0; }
      .production-overview-head { grid-template-columns: 1fr; }
      .production-action { justify-self: stretch; text-align: center; }
      .production-stage-list { grid-template-columns: 1fr 1fr; }
      .production-stage-list li:nth-child(2n) { border-right: 0; }
    }
    @media (max-width: 760px) {
      .side-rail { grid-template-columns: 1fr; padding: 12px; }
      .rail-nav { grid-template-columns: 1fr 1fr; }
      .topbar { padding: 16px; }
      .topbar-inner { grid-template-columns: 1fr; }
      .topbar-status { min-width: 0; }
      .section-head { flex-direction: column; align-items: stretch; }
      .section-head > button, .section-head form, .section-head .toolbar { width: 100%; justify-content: flex-start; }
      .auth-form { justify-content: flex-start; }
      main { width: min(100% - 20px, 1380px); padding-top: 12px; }
      section { padding: 13px; }
      .metrics { grid-template-columns: 1fr; }
      .metric, .metric:nth-child(5n), .metric:nth-child(2n) { border-right: 0; }
      .endpoint { grid-template-columns: 1fr; }
      .toolbar input[type="search"], .auth-form input { min-width: 0; width: 100%; }
      .onebot-setting { grid-template-columns: 1fr; }
      .llm-form, .provider-summary, .result-strip { grid-template-columns: 1fr; }
      .acceptance-evidence-form { grid-template-columns: 1fr; }
      .provider-item, .provider-item:nth-child(2n) { border-right: 0; border-bottom: 1px solid var(--line-soft); }
      .result-strip div, .result-strip div:nth-child(2n) { border-right: 0; border-bottom: 1px solid var(--line-soft); }
      .production-stage-list { grid-template-columns: 1fr; }
      .production-stage-list li, .production-stage-list li:nth-child(2n) {
        border-right: 0;
        border-bottom: 1px solid var(--line-soft);
      }
      .production-stage-list li:last-child { border-bottom: 0; }
    }
  </style>
</head>
<body>
  <div class="console-shell">
    <aside class="side-rail" aria-label="SuperBot 控制台导航">
      <div class="rail-brand">
        <div class="rail-mark">SB</div>
        <p class="rail-title">SuperBot</p>
        <p class="rail-subtitle">机器人框架聚合控制台</p>
      </div>
      <nav class="rail-nav">
        <a href="#status">运行总览</a>
        <a href="#action-center-card">下一步</a>
        <a href="#production-start-card">生产启动</a>
        <a href="#onebot-guide-card">NapCat 接入</a>
        <a href="#scanner-guide-card">框架扫描</a>
        <a href="#llm-provider-card">AI 供应商</a>
        <a href="#acceptance-card">生产验收</a>
        <a href="#artifact-browser-card">产物中心</a>
        <a href="#diagnostics-card">运行诊断</a>
        <a href="#onebot-action-card">OneBot 测试</a>
        <a href="#policy-guide-card">安全策略</a>
        <a href="#connections-card">OneBot 连接</a>
        <a href="#scanners-card">插件扫描</a>
        <a href="#capability-guide-card">能力启用</a>
        <a href="#capabilities-card">能力管理</a>
        <a href="#policies-card">权限策略</a>
        <a href="#traces-card">运行日志</a>
      </nav>
      <div class="rail-note">先接 NapCat，再扫外部框架，最后让 AI 供应商参与能力选择。</div>
    </aside>
    <div class="workspace">
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="eyebrow">本地运行面板</div>
        <h1>SuperBot 控制台</h1>
        <p>这里集中查看机器人运行状态、NapCat/OneBot 连接、插件能力扫描、权限策略和运行日志。</p>
      </div>
      <div class="topbar-status">
        <span>默认反向 WS</span>
        <strong>4612 /onebot/v11/ws</strong>
      </div>
      <form id="auth-form" class="auth-form">
        <input id="token-input" name="token" type="password" autocomplete="off" placeholder="控制 API Token">
        <button class="primary">使用 Token</button>
        <button type="button" id="clear-token">清空</button>
      </form>
    </div>
  </header>

  <main>
    <div id="notice" class="notice" data-state="idle"></div>

    <div class="hero">
      <section id="status" class="status-panel">
        <div class="section-head">
          <div>
            <h2>总览状态</h2>
            <p class="section-help">先看这里：如果控制台、应用、OneBot 都正常，后面配置才有意义。</p>
          </div>
          <button id="refresh-all" class="subtle">刷新全部</button>
        </div>
        <div id="status-grid" class="metrics"></div>
        <div id="production-overview" class="production-overview" aria-live="polite">
          <div class="production-overview-head">
            <div class="production-score">
              <span>生产完成度</span>
              <strong>加载中</strong>
              <small>正在读取验收状态</small>
            </div>
            <div class="production-next">
              <span>当前最该处理</span>
              <strong>等待验收数据</strong>
              <p>刷新后会显示阻塞项和下一步。</p>
            </div>
            <a class="production-action" href="#acceptance-card">查看验收</a>
          </div>
          <ul id="production-stage-list" class="production-stage-list"></ul>
        </div>
        <div class="endpoint">
          <input id="onebot-url" readonly value="__DEFAULT_ONEBOT_WS_URL__" aria-label="NapCat OneBot WebSocket URL">
          <button id="copy-onebot-url">复制 WS 地址</button>
        </div>
        <div class="nav-row">
          <a href="#diagnostics-card">诊断</a>
          <a href="#action-center-card">下一步</a>
          <a href="#production-start-card">启动</a>
          <a href="#onebot-guide-card">NapCat</a>
          <a href="#onebot-action-card">测试</a>
          <a href="#scanner-guide-card">框架</a>
          <a href="#acceptance-card">验收</a>
          <a href="#artifact-browser-card">产物</a>
          <a href="#connections-card">连接</a>
          <a href="#llm-provider-card">AI</a>
          <a href="#policy-guide-card">安全</a>
          <a href="#scanners-card">扫描器</a>
          <a href="#capability-guide-card">启用</a>
          <a href="#capabilities-card">能力</a>
          <a href="#policies-card">策略</a>
          <a href="#traces-card">日志</a>
        </div>
      </section>

      <section id="guide" class="guide-panel">
        <div class="section-head">
          <div>
            <h2>使用说明</h2>
            <p class="section-help">按这个顺序操作，就能判断当前效果是不是你要的 SuperBot。</p>
          </div>
        </div>
        <ol class="guide-list">
          <li><span>1</span>把 NapCat 反向 WebSocket 填成左侧地址，默认是 <code>ws://ip:4612/onebot/v11/ws</code>。</li>
          <li><span>2</span>连接成功后，“OneBot 在线”会变成 1 或更多，连接表会出现 QQ 的 <code>self_id</code>。</li>
          <li><span>3</span>在“扫描器”里填外部框架目录，例如 Yunzai、AstrBot、NoneBot，再点“扫描全部”。</li>
          <li><span>4</span>在“AI 供应商”里填 OpenAI 兼容接口、API Key 和模型，让 LLM 参与能力选择。</li>
          <li><span>5</span>扫描出来的插件会进入“能力管理”，可以启用、停用，并设置风险等级和发送方式。</li>
          <li><span>6</span>“运行日志”用于核对 SuperBot 做了什么；“诊断”用于判断生产配置是否还能上线。</li>
        </ol>
        <div class="compare-box">
          你想要的效果应该是：网页上能看到机器人是否启动、NapCat 是否连上、外部框架插件是否被识别、哪些能力可调用、权限策略是否安全，以及最近一次扫描或调用发生了什么。
        </div>
      </section>
    </div>

    <section id="action-center-card" class="action-center-panel">
      <div class="section-head">
        <div>
          <h2>下一步行动中心</h2>
          <p class="section-help">这里把生产验收、启动、NapCat、框架扫描、能力启用、安全策略和产物状态汇总成一个优先级队列。先处理第一项，再刷新本页。</p>
        </div>
        <button id="refresh-action-center" class="subtle">刷新行动中心</button>
      </div>
      <div id="action-center-summary" class="result-strip"></div>
      <div class="action-center-layout">
        <div>
          <h3>优先处理队列</h3>
          <ol id="action-center-list" class="action-list"></ol>
        </div>
        <div>
          <h3>关键命令</h3>
          <div id="action-center-readiness" class="readiness-gap-card" data-state="loading"></div>
          <div id="action-center-commands" class="action-command-list"></div>
          <details class="technical-detail">
            <summary>技术详情（默认折叠）</summary>
            <pre id="action-center-preview">等待加载下一步行动...</pre>
          </details>
        </div>
      </div>
    </section>

    <section id="production-start-card" class="production-start-panel">
      <div class="section-head">
        <div>
          <h2>生产启动向导</h2>
          <p class="section-help">这里把从“本地能看页面”到“真实生产可验收”的启动命令集中起来。页面只显示环境变量占位，不回显真实 token 或 AI 密钥。</p>
        </div>
        <button id="refresh-production-start" class="subtle">刷新启动向导</button>
      </div>
      <div id="production-start-summary" class="result-strip"></div>
      <div class="production-start-grid">
        <div>
          <h3>上线前必须确认</h3>
          <ul id="production-start-checklist" class="acceptance-list"></ul>
          <h3>下一步</h3>
          <ol id="startup-next-steps" class="startup-next-steps"></ol>
        </div>
        <div class="command-stack">
          <div class="command-block">
            <h3><span>生成控制台 Token</span><button type="button" class="copy-command" data-copy-target="startup-api-token-command">复制</button></h3>
            <pre id="startup-api-token-command">等待加载...</pre>
          </div>
          <div class="command-block">
            <h3><span>生成 OneBot Token</span><button type="button" class="copy-command" data-copy-target="startup-onebot-token-command">复制</button></h3>
            <pre id="startup-onebot-token-command">等待加载...</pre>
          </div>
          <div class="command-block">
            <h3><span>配置校验命令</span><button type="button" class="copy-command" data-copy-target="production-validate-command">复制</button></h3>
            <pre id="production-validate-command">等待加载...</pre>
          </div>
          <div class="command-block">
            <h3><span>生产重启命令</span><button type="button" class="copy-command" data-copy-target="production-start-command">复制</button></h3>
            <pre id="production-start-command">等待加载...</pre>
          </div>
          <div class="command-block">
            <h3><span>生产预检命令</span><button type="button" class="copy-command" data-copy-target="production-preflight-command">复制</button></h3>
            <pre id="production-preflight-command">等待加载...</pre>
          </div>
        </div>
      </div>
    </section>

    <section id="onebot-guide-card" class="onebot-guide-panel">
      <div class="section-head">
        <div>
          <h2>NapCat 接入向导</h2>
          <p class="section-help">先把这里跑通，再做后面的生产验收。SuperBot 默认等待 NapCat 连到 <code>ws://ip:4612/onebot/v11/ws</code>。</p>
        </div>
        <button id="refresh-onebot-guide" class="subtle">刷新接入状态</button>
      </div>
      <div id="onebot-guide-summary" class="result-strip"></div>
      <div class="onebot-guide-layout">
        <div>
          <h3>NapCat 里这样填</h3>
          <div id="onebot-settings" class="onebot-settings"></div>
          <div class="endpoint">
            <input id="onebot-guide-url" readonly value="__DEFAULT_ONEBOT_WS_URL__" aria-label="NapCat 推荐 WebSocket URL">
            <button id="copy-onebot-guide-url">复制接入地址</button>
          </div>
        </div>
        <div>
          <h3>接入检查</h3>
          <ul id="onebot-guide-checklist" class="acceptance-list"></ul>
        </div>
      </div>
      <details class="technical-detail">
        <summary>技术详情（默认折叠）</summary>
        <pre id="onebot-guide-preview">等待加载 NapCat 接入状态...</pre>
      </details>
    </section>

    <section id="scanner-guide-card" class="scanner-guide-panel">
      <div class="section-head">
        <div>
          <h2>框架扫描向导</h2>
          <p class="section-help">这里判断外部机器人框架目录是否已经准备好。最终生产证据必须来自 SuperBot 仓库外的真实框架根目录。</p>
        </div>
        <button id="refresh-scanner-guide" class="subtle">刷新扫描状态</button>
      </div>
      <div id="scanner-guide-summary" class="result-strip"></div>
      <div class="scanner-guide-layout">
        <div>
          <h3>框架目录状态</h3>
          <div class="table-wrap">
            <table class="scanner-guide-table">
              <thead><tr><th>框架</th><th>状态</th><th>目录</th><th>能力</th><th>下一步</th></tr></thead>
              <tbody id="scanner-guide-frameworks"></tbody>
            </table>
          </div>
        </div>
        <div>
          <h3>扫描检查</h3>
          <ul id="scanner-guide-checklist" class="acceptance-list"></ul>
        </div>
      </div>
      <p class="artifact-preview-note">这个向导不会自动扫描。保存真实目录后，去“插件扫描器”点击“扫描全部”，再到“能力管理”启用需要验收的能力。</p>
      <details class="technical-detail">
        <summary>技术详情（默认折叠）</summary>
        <pre id="scanner-guide-preview">等待加载框架扫描状态...</pre>
      </details>
    </section>

    <section id="acceptance-card" class="acceptance-panel">
      <div class="section-head">
        <div>
          <h2>生产验收</h2>
          <p class="section-help">这里不是普通状态灯，而是最终能不能说“SuperBot 真正完成”的缺口清单。</p>
        </div>
        <button id="refresh-acceptance" class="subtle">刷新验收状态</button>
      </div>
      <p class="acceptance-copy">最终完成必须同时具备真实 NapCat/OneBot 连接、仓库外部真实框架扫描、真实 QQ 触发、闭环 trace、NapCat 发送证据，以及 <code>superbot-acceptance verify --require-capture-summary</code> 通过。缺任何一项都不能算 100%。</p>
      <div id="acceptance-summary" class="result-strip"></div>
      <div id="acceptance-readiness-gaps" class="readiness-gap-card" data-state="loading"></div>
      <form id="acceptance-evidence-form" class="acceptance-evidence-form">
        <div class="field">
          <label for="acceptance-trigger-message">真实 QQ 触发消息</label>
          <input id="acceptance-trigger-message" name="trigger_message" placeholder="例如 superbot draw kitten">
        </div>
        <div class="field">
          <label for="acceptance-qq-group-id">QQ群号</label>
          <input id="acceptance-qq-group-id" name="qq_group_id" inputmode="numeric" placeholder="群验收填写">
        </div>
        <div class="field">
          <label for="acceptance-qq-user-id">私聊用户号</label>
          <input id="acceptance-qq-user-id" name="qq_user_id" inputmode="numeric" placeholder="私聊验收填写">
        </div>
        <div class="field wide">
          <label for="acceptance-napcat-action-log">NapCat 原始动作日志路径</label>
          <input id="acceptance-napcat-action-log" name="napcat_action_log" placeholder="C:\\captures\\napcat-send.jsonl">
        </div>
        <div class="field">
          <label for="acceptance-expect-capability-id">期望能力 ID</label>
          <input id="acceptance-expect-capability-id" name="expect_capability_id" placeholder="多个用逗号分隔">
        </div>
        <div class="field wide">
          <label for="acceptance-napcat-action-screenshot">NapCat 发送截图路径</label>
          <input id="acceptance-napcat-action-screenshot" name="napcat_action_screenshot" placeholder="可选，多个用逗号分隔">
        </div>
        <div class="form-actions">
          <button type="submit">应用参数并刷新验收</button>
          <button type="button" id="clear-acceptance-evidence" class="subtle">清空参数</button>
          <p class="acceptance-evidence-note">这里只影响本页生成的验收 runbook 和缺口判断，不会写入配置文件，也不会保存任何 token。</p>
        </div>
      </form>
      <div class="acceptance-layout">
        <div>
          <h3>当前缺口</h3>
          <ul id="acceptance-checklist" class="acceptance-list"></ul>
        </div>
        <div class="acceptance-actions">
          <h3>下一步验收顺序</h3>
          <div class="table-wrap">
            <table><thead><tr><th>顺序</th><th>步骤</th><th>类型</th><th>说明</th></tr></thead><tbody id="acceptance-runbook"></tbody></table>
          </div>
          <h3>验收命令包</h3>
          <p class="artifact-preview-note">这些命令会把关键 JSON 产物保存到 <code>.superbot/acceptance/</code>，按 runbook 顺序复制执行，能减少漏存证据的概率。</p>
          <div id="acceptance-command-package" class="action-command-list"></div>
        </div>
      </div>
      <details class="technical-detail">
        <summary>技术详情（默认折叠）</summary>
        <pre id="acceptance-artifacts">等待加载验收状态...</pre>
      </details>
    </section>

    <section id="artifact-browser-card" class="artifact-panel">
      <div class="section-head">
        <div>
          <h2>产物中心</h2>
          <p class="section-help">这里只读展示本机保存的验收产物和就绪检查产物。页面会做脱敏摘要，不直接展开原始日志和密钥类字段。</p>
        </div>
        <button id="refresh-artifacts" class="subtle">刷新产物</button>
      </div>
      <div id="artifact-summary" class="result-strip"></div>
      <div class="artifact-layout">
        <div>
          <h3>验收产物</h3>
          <div class="table-wrap">
            <table class="artifact-table">
              <thead><tr><th>产物</th><th>状态</th><th>大小</th><th>路径</th></tr></thead>
              <tbody id="acceptance-artifacts-list"></tbody>
            </table>
          </div>
        </div>
        <div>
          <h3>就绪检查</h3>
          <div class="table-wrap">
            <table class="artifact-table">
              <thead><tr><th>运行</th><th>状态</th><th>摘要</th><th>路径</th></tr></thead>
              <tbody id="readiness-artifacts-list"></tbody>
            </table>
          </div>
        </div>
      </div>
      <p class="artifact-preview-note">下方是摘要预览：用于定位缺口，不用于复制完整证据。最终生产验收仍以命令生成的 JSON 文件和 <code>superbot-acceptance verify --require-capture-summary</code> 为准。</p>
      <details class="technical-detail">
        <summary>技术详情（默认折叠）</summary>
        <pre id="artifact-preview">等待加载产物摘要...</pre>
      </details>
    </section>

    <section id="llm-provider-card" class="llm-panel">
      <div class="section-head">
        <div>
          <div class="llm-kicker">LLM 能力路由</div>
          <h2>AI 供应商</h2>
          <p class="section-help">这里配置 OpenAI 兼容模型接口。保存后，任务编排器会立即用这个模型判断“这句话应该调用哪个插件能力”。</p>
        </div>
        <button id="refresh-llm-provider" class="subtle">刷新配置</button>
      </div>
      <p class="provider-help">填写方式：接口地址填供应商的 <code>/v1</code> 地址，密钥只保存在本机配置文件里，页面只显示脱敏预览；模型编号填供应商后台给你的模型 ID。保存时密钥留空表示保留旧密钥；要撤销已保存的密钥，请点“清除密钥”。点“测试模型”会发一条路由探测，不会把密钥打印出来。</p>
      <div id="llm-provider-summary" class="provider-summary"></div>
      <form id="llm-provider-form" class="llm-form">
        <div class="field">
          <label for="llm-provider-name">供应商名称</label>
          <input id="llm-provider-name" name="name" placeholder="例如 Akiyo">
        </div>
        <div class="field">
          <label for="llm-api-base">接口地址</label>
          <input id="llm-api-base" name="api_base" placeholder="https://api.akiyo.fun/v1">
        </div>
        <div class="field">
          <label for="llm-model">模型编号</label>
          <input id="llm-model" name="model" placeholder="gpt-5.5">
        </div>
        <div class="field">
          <label for="llm-timeout">超时秒数</label>
          <input id="llm-timeout" name="timeout" type="number" min="1" max="120" step="1" value="10">
        </div>
        <label class="checkbox full"><input id="llm-json-mode" name="json_mode" type="checkbox"> 请求结构化输出格式（供应商支持时开启）</label>
        <div class="field full">
          <label for="llm-api-key">密钥</label>
          <input id="llm-api-key" name="api_key" type="password" autocomplete="off" placeholder="留空表示保留已保存的密钥">
        </div>
        <div class="field full">
          <label for="llm-test-message">测试消息</label>
          <input id="llm-test-message" name="message" placeholder="superbot 帮我画一只猫">
        </div>
        <div class="llm-actions full">
          <button class="primary">保存供应商</button>
          <button type="button" id="test-llm-provider">测试模型</button>
          <button type="button" id="clear-llm-secret" class="subtle">清除密钥</button>
          <button type="button" id="clear-llm-provider">清空供应商</button>
        </div>
      </form>
      <div id="llm-provider-result-summary" class="result-strip"></div>
      <details class="technical-detail">
        <summary>LLM 测试原始返回（默认折叠）</summary>
        <pre id="llm-provider-result">[]</pre>
      </details>
    </section>

    <div class="grid">
      <section id="diagnostics-card">
        <div class="section-head">
          <div>
            <h2>运行诊断</h2>
            <p class="section-help">用来检查配置是否完整，生产模式会更严格。</p>
          </div>
          <form id="diagnostics-form" class="toolbar">
            <label class="checkbox"><input id="diagnostics-production" type="checkbox" checked> 生产检查</label>
            <label class="checkbox"><input id="diagnostics-strict" type="checkbox"> 严格模式</label>
            <button>运行诊断</button>
          </form>
        </div>
        <div id="diagnostics-summary" class="metrics"></div>
        <div class="table-wrap">
          <table><thead><tr><th>级别</th><th>代码</th><th>说明</th></tr></thead><tbody id="diagnostics"></tbody></table>
        </div>
      </section>

      <section id="onebot-action-card">
        <div class="section-head">
          <div>
            <h2>OneBot 测试动作</h2>
            <p class="section-help">用于确认连接是否可用；发送消息前必须勾选确认。</p>
          </div>
          <button id="refresh-onebot-action" class="subtle">刷新连接</button>
        </div>
        <form id="onebot-action-form">
          <input id="onebot-self-id" name="self_id" placeholder="机器人 self_id">
          <select id="onebot-action" name="action">
            <option value="get_status">获取状态</option>
            <option value="get_login_info">获取登录信息</option>
            <option value="send_private_msg">发送私聊消息</option>
            <option value="send_group_msg">发送群消息</option>
          </select>
          <input id="onebot-target-id" name="target_id" placeholder="用户 QQ / 群号">
          <input id="onebot-message" name="message" placeholder="测试消息内容">
          <label class="checkbox"><input id="onebot-confirm-send" name="confirm_send" type="checkbox"> 我确认要发送</label>
          <button class="primary">执行动作</button>
        </form>
        <details class="technical-detail">
          <summary>OneBot 动作原始返回（默认折叠）</summary>
          <pre id="onebot-action-result">[]</pre>
        </details>
      </section>
    </div>

    <section id="capability-guide-card" class="capability-guide-panel">
      <div class="section-head">
        <div>
          <h2>能力启用向导</h2>
          <p class="section-help">这里判断 SuperBot 是否已经有可让 LLM 调用的插件能力。先扫描真实框架，再至少启用一个能力用于验收。</p>
        </div>
        <button id="refresh-capability-guide" class="subtle">刷新能力向导</button>
      </div>
      <div id="capability-guide-summary" class="result-strip"></div>
      <div class="capability-guide-layout">
        <div>
          <h3>启用检查</h3>
          <ul id="capability-guide-checklist" class="acceptance-list"></ul>
        </div>
        <div>
          <h3>推荐先看这些能力</h3>
          <ul id="capability-guide-recommendations" class="recommendation-list"></ul>
        </div>
      </div>
      <p class="artifact-preview-note">低风险能力适合先做验收；高风险或需要 owner 的能力，请先到“安全策略向导”配置主人 QQ。</p>
    </section>

    <section id="capabilities-card">
      <div class="section-head">
        <div>
          <h2>能力管理</h2>
          <p class="section-help">这里是 SuperBot 学到的外部框架插件能力。启用后，LLM 调度才会考虑调用。</p>
        </div>
        <form id="capability-filters" class="toolbar">
          <input id="capability-query" type="search" placeholder="搜索能力 ID 或说明">
          <select id="capability-framework">
            <option value="">全部框架</option>
          </select>
          <select id="capability-enabled">
            <option value="">全部状态</option>
            <option value="true">只看已启用</option>
            <option value="false">只看已停用</option>
          </select>
          <button>筛选</button>
        </form>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>能力 ID</th><th>来源框架</th><th>状态</th><th>风险</th><th>发送方式</th><th>确认策略</th><th>权限项</th><th>操作</th></tr></thead>
          <tbody id="capabilities"></tbody>
        </table>
      </div>
    </section>

    <section id="policy-guide-card" class="policy-guide-panel">
      <div class="section-head">
        <div>
          <h2>安全策略向导</h2>
          <p class="section-help">这里解释生产验收里的“高风险权限策略”为什么还没通过。先配置主人 QQ，再决定用户和群白名单。</p>
        </div>
        <button id="refresh-policy-guide" class="subtle">刷新策略向导</button>
      </div>
      <div id="policy-guide-summary" class="result-strip"></div>
      <div class="policy-guide-layout">
        <div>
          <h3>安全检查</h3>
          <ul id="policy-guide-checklist" class="acceptance-list"></ul>
        </div>
        <div>
          <h3>当前策略摘要</h3>
          <details class="technical-detail">
            <summary>技术详情（默认折叠）</summary>
            <pre id="policy-guide-current">等待加载策略摘要...</pre>
          </details>
        </div>
      </div>
      <p class="artifact-preview-note">主人 QQ 是能批准高风险动作的人，不是机器人自己的 self_id。已经连接的机器人账号只用于核对 OneBot 连接身份。</p>
    </section>

    <div class="wide-grid">
      <section id="scanners-card">
        <div class="section-head">
          <div>
            <h2>插件扫描器</h2>
            <p class="section-help">把外部机器人框架目录交给扫描器，SuperBot 会整理出可调用能力。</p>
          </div>
          <button id="scan-all" class="primary">扫描全部</button>
        </div>
        <form id="scanner-form">
          <select name="framework">
            <option value="yunzai">Yunzai</option>
            <option value="astrbot">AstrBot</option>
            <option value="nonebot">NoneBot</option>
            <option value="gsuid_core">GsuidCore</option>
            <option value="koishi">Koishi</option>
            <option value="kivibot">KiviBot</option>
          </select>
          <input name="root_path" placeholder="外部框架目录，例如 C:\\bots\\Yunzai">
          <label class="checkbox"><input type="checkbox" name="enabled" checked> 启用扫描器</label>
          <button class="primary">保存扫描器</button>
        </form>
        <div class="table-wrap">
          <table><thead><tr><th>框架</th><th>目录</th><th>状态</th><th>操作</th></tr></thead><tbody id="scanners"></tbody></table>
        </div>
        <details class="technical-detail">
          <summary>扫描原始结果（默认折叠）</summary>
          <pre id="scan-results">[]</pre>
        </details>
      </section>

      <section id="policies-card">
        <div class="section-head">
          <div>
            <h2>权限与发送策略</h2>
            <p class="section-help">决定谁能触发能力、默认由 SuperBot 发送还是交给外部框架发送。</p>
          </div>
          <button id="reload-policies" class="subtle">重新读取</button>
        </div>
        <form id="policy-form">
          <div class="policy-grid">
            <div class="field">
              <label for="policy-delivery">默认发送方式</label>
              <select id="policy-delivery" name="default_mode">
                <option value="superbot_send">SuperBot 统一发送</option>
                <option value="framework_direct_send">外部框架直接发送</option>
              </select>
            </div>
            <label class="checkbox"><input id="policy-high-risk-owner" name="high_risk_requires_owner" type="checkbox"> 高风险能力必须主人确认</label>
            <div class="field"><label for="policy-owners">主人 QQ</label><input id="policy-owners" name="owners" placeholder="10000, 20000"></div>
            <div class="field"><label for="policy-user-whitelist">用户白名单</label><input id="policy-user-whitelist" name="user_whitelist" placeholder="留空表示不限制"></div>
            <div class="field"><label for="policy-user-blacklist">用户黑名单</label><input id="policy-user-blacklist" name="user_blacklist"></div>
            <div class="field"><label for="policy-group-whitelist">群白名单</label><input id="policy-group-whitelist" name="group_whitelist" placeholder="留空表示不限制"></div>
            <div class="field"><label for="policy-group-blacklist">群黑名单</label><input id="policy-group-blacklist" name="group_blacklist"></div>
            <div class="field full"><label for="policy-overrides">单个能力发送方式覆盖 JSON</label><textarea id="policy-overrides" name="overrides" spellcheck="false">{}</textarea></div>
          </div>
          <button class="primary">保存策略</button>
        </form>
      </section>
    </div>

    <div class="grid">
      <section id="connections-card">
        <div class="section-head">
          <div>
            <h2>OneBot 连接</h2>
            <p class="section-help">NapCat 或其他 OneBot 客户端连上后，会在这里显示。</p>
          </div>
          <button id="refresh-connections" class="subtle">刷新连接</button>
        </div>
        <div class="table-wrap">
          <table><thead><tr><th>机器人 self_id</th><th>来源地址</th><th>连接时间</th><th>等待中的 API</th><th>重连次数</th></tr></thead><tbody id="connections"></tbody></table>
        </div>
      </section>

      <section id="traces-card">
        <div class="section-head">
          <div>
            <h2>运行日志</h2>
            <p class="section-help">最近的扫描、策略修改、连接变化和调度记录会在这里脱敏显示。</p>
          </div>
          <form id="trace-filters" class="toolbar">
            <input id="trace-stage" placeholder="阶段，例如 scanner">
            <input id="trace-query" type="search" placeholder="搜索日志">
            <button>筛选日志</button>
          </form>
        </div>
        <div class="table-wrap">
          <table><thead><tr><th>阶段</th><th>事件</th><th>时间</th><th>数据</th></tr></thead><tbody id="traces"></tbody></table>
        </div>
      </section>
    </div>
  </main>
    </div>
  </div>

  <script>
    const TOKEN_STORAGE_KEY = 'superbot.control.token';
    const DEFAULT_ONEBOT_WS_PORT = __DEFAULT_ONEBOT_WS_PORT__;
    const DEFAULT_ONEBOT_WS_PATH = '__DEFAULT_ONEBOT_WS_PATH__';
    const DELIVERY_MODES = ['inherit', 'superbot_send', 'framework_direct_send'];
    const POLICY_DELIVERY_MODES = ['superbot_send', 'framework_direct_send'];
    const CONFIRMATION_POLICIES = ['auto', 'always', 'never'];
    const RISK_LEVELS = ['low', 'medium', 'high', 'critical'];
    const LABELS = {
      openai_compatible: 'OpenAI 兼容',
      json_http: 'HTTP JSON',
      inherit: '跟随默认',
      superbot_send: 'SuperBot 发送',
      framework_direct_send: '框架直发',
      auto: '自动判断',
      always: '总是确认',
      never: '不确认',
      low: '低',
      medium: '中',
      high: '高',
      critical: '严重',
      error: '错误',
      warning: '警告',
      info: '信息',
      enabled: '已启用',
      disabled: '已停用',
      running: '运行中',
      stopped: '已停止',
      started: '已启动',
      not_started: '未启动',
      open: '未加锁',
      token_required: '需要 Token',
      orchestrator_on: '任务编排已开启',
      orchestrator_off: '任务编排未开启',
      reverse_ws_enabled: '反向 WS 已开启',
      reverse_ws_default: '使用默认反向 WS',
      openai_compatible: 'OpenAI 兼容',
      json_http: 'HTTP 决策服务'
    };
    const ACCEPTANCE_STEP_LABELS = {
      preflight: '生产预检',
      start_service: '启动服务',
      connect_onebot: '连接 NapCat',
      smoke: '运行 smoke',
      onebot_smoke: 'OneBot 握手',
      external_evidence: '外部证据',
      capture_before: '触发前快照',
      napcat_action_log_baseline: '复制 NapCat 基线',
      trigger_qq: '发送 QQ 触发',
      capture_after: '触发后采集',
      verify: '最终校验'
    };
    const ACCEPTANCE_KIND_LABELS = {
      command: '命令',
      long_running_command: '常驻命令',
      manual: '人工操作'
    };
    const ACCEPTANCE_STEP_NOTES = {
      preflight: '进入验收窗口前先跑，确认生产配置和扫描结果没有明显问题。',
      start_service: '单独开一个终端启动，并在整个验收采集期间保持运行。',
      connect_onebot: '在 NapCat 或兼容 OneBot 客户端里填写反向 WebSocket 地址。',
      smoke: '服务和真实 OneBot 连接就绪后运行，保存部署 smoke 证据。',
      onebot_smoke: '额外做一次临时 OneBot 握手，确认连接能被控制台看见。',
      external_evidence: '真实 QQ 触发前，确认真实 self_id 和外部框架根目录可见。',
      capture_before: '保存触发前的 trace 和运行状态，作为后续对比基线。',
      napcat_action_log_baseline: 'QQ 触发前复制 NapCat 原始动作日志，后续必须证明发送记录是新增的。',
      trigger_qq: '用真实 QQ 群或私聊发送本次验收触发消息。',
      capture_after: '触发后采集状态、等待证据到齐，并运行内嵌 evidence gate。',
      verify: '所有 JSON 产物保存后运行，这是最终机器验收 gate。'
    };
    const ACCEPTANCE_ACTION_TARGETS = {
      control_api_token: '#production-start-card',
      task_orchestrator: '#status',
      llm_provider: '#llm-provider-card',
      onebot_reverse_ws: '#production-start-card',
      real_onebot_connection: '#onebot-guide-card',
      external_framework_root: '#scanner-guide-card',
      enabled_capability: '#capability-guide-card',
      owner_policy: '#policy-guide-card',
      production_diagnostics: '#diagnostics-card',
      qq_closed_loop_trace: '#traces-card',
      production_artifacts: '#artifact-browser-card'
    };
    const PRODUCTION_STAGES = [
      {
        label: 'NapCat 接入',
        href: '#onebot-guide-card',
        checks: ['onebot_reverse_ws', 'real_onebot_connection'],
        detail: '反向 WS 和真实 QQ self_id'
      },
      {
        label: 'AI 供应商',
        href: '#llm-provider-card',
        checks: ['llm_provider'],
        detail: '当前模型已测试通过'
      },
      {
        label: '框架扫描',
        href: '#scanner-guide-card',
        checks: ['external_framework_root'],
        detail: '仓库外真实框架目录'
      },
      {
        label: '能力启用',
        href: '#capability-guide-card',
        checks: ['enabled_capability', 'owner_policy'],
        detail: '可调用能力和权限策略'
      },
      {
        label: '生产证据',
        href: '#acceptance-card',
        checks: ['production_diagnostics', 'qq_closed_loop_trace', 'production_artifacts'],
        detail: '真实 QQ 闭环和最终 verify'
      }
    ];
    let controlToken = '';
    let currentPolicies = null;
    const notice = document.getElementById('notice');
    const tokenInput = document.getElementById('token-input');
    function readStoredToken() {
      try {
        return sessionStorage.getItem(TOKEN_STORAGE_KEY) || '';
      } catch {
        return '';
      }
    }
    function writeStoredToken(token) {
      try {
        if (token) sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
        else sessionStorage.removeItem(TOKEN_STORAGE_KEY);
      } catch {
        return;
      }
    }
    function readFragmentToken() {
      const fragment = window.location.hash ? window.location.hash.slice(1).replace(/^[?]/, '') : '';
      if (!fragment) return '';
      return (new URLSearchParams(fragment).get('token') || '').trim();
    }
    function setControlToken(token) {
      controlToken = String(token || '').trim();
      tokenInput.value = controlToken;
      writeStoredToken(controlToken);
    }
    const fragmentToken = readFragmentToken();
    setControlToken(fragmentToken || readStoredToken());
    if (fragmentToken && window.history?.replaceState) {
      window.history.replaceState(null, document.title, window.location.pathname || '/');
    }
    async function json(url, options) {
      const request = Object.assign({}, options || {});
      request.headers = Object.assign({}, request.headers || {});
      if (controlToken) request.headers['X-SuperBot-Token'] = controlToken;
      if (request.body && !request.headers['Content-Type']) request.headers['Content-Type'] = 'application/json';
      const response = await fetch(url, request);
      if (!response.ok) throw new Error(await responseError(response));
      return response.json();
    }
    async function responseError(response) {
      const text = await response.text();
      try {
        const body = JSON.parse(text);
        return body?.error?.message || body?.error?.code || response.statusText;
      } catch {
        return text || response.statusText;
      }
    }
    function showNotice(message, state) {
      notice.textContent = message || '';
      notice.dataset.state = message ? (state || 'ok') : 'idle';
    }
    function loadErrorText(error) {
      return error?.message || String(error || '未知错误');
    }
    function renderSectionLoadError(label, error, targetId, columns) {
      const target = document.getElementById(targetId);
      if (!target) return;
      const markup = `<div class="section-error"><strong>${escapeHtml(label)}加载失败</strong><span>${escapeHtml(loadErrorText(error))}</span></div>`;
      if (columns) target.innerHTML = `<tr><td colspan="${Number(columns) || 1}">${markup}</td></tr>`;
      else target.innerHTML = markup;
    }
    async function loadDashboardSection(label, work, onError) {
      try {
        await work();
        return null;
      } catch (error) {
        if (onError) onError(error);
        return { label, message: loadErrorText(error) };
      }
    }
    async function writeClipboardText(text) {
      const value = String(text || '').trim();
      if (!value) return false;
      if (navigator.clipboard?.writeText) {
        try {
          await navigator.clipboard.writeText(value);
          return true;
        } catch {
          // Fall back to the textarea path below when the browser blocks clipboard access.
        }
      }
      const textarea = document.createElement('textarea');
      textarea.value = value;
      textarea.setAttribute('readonly', '');
      textarea.style.position = 'fixed';
      textarea.style.left = '-9999px';
      textarea.style.top = '0';
      document.body.appendChild(textarea);
      try {
        textarea.focus();
        textarea.select();
        return document.execCommand ? document.execCommand('copy') : false;
      } catch {
        return false;
      } finally {
        document.body.removeChild(textarea);
      }
    }
    async function copyCommandText(targetId) {
      const target = targetId ? document.getElementById(targetId) : null;
      if (!target) {
        showNotice('没有找到要复制的命令。', 'error');
        return;
      }
      const ok = await writeClipboardText(target.textContent);
      showNotice(ok ? '命令已复制。' : '复制失败，请手动选择命令。', ok ? 'ok' : 'error');
    }
    async function withBusy(button, work) {
      if (button) button.disabled = true;
      try {
        await work();
      } catch (error) {
        showNotice(error.message || String(error), 'error');
      } finally {
        if (button) button.disabled = false;
      }
    }
    function escapeHtml(value) {
      return String(value ?? '').replace(/[&<>"']/g, (char) => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;'
      }[char]));
    }
    function labelFor(value) {
      return LABELS[String(value)] || String(value ?? '');
    }
    function asList(value) {
      if (!value) return [];
      if (Array.isArray(value)) return value.map((item) => String(item).trim()).filter(Boolean);
      return String(value).split(',').map((item) => item.trim()).filter(Boolean);
    }
    function optionList(values, selected) {
      return values.map((value) => `<option value="${escapeHtml(value)}" ${String(selected) === value ? 'selected' : ''}>${escapeHtml(labelFor(value))}</option>`).join('');
    }
    function metric(label, value, muted) {
      return `<div class="metric"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong>${muted ? `<small>${escapeHtml(muted)}</small>` : ''}</div>`;
    }
    function providerItem(label, value) {
      return `<div class="provider-item"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value || '未配置')}</strong></div>`;
    }
    function resultItem(label, value) {
      return `<div><span>${escapeHtml(label)}</span><strong>${escapeHtml(value || '无')}</strong></div>`;
    }
    function checklistById(checks) {
      return Object.fromEntries((Array.isArray(checks) ? checks : []).map((item) => [item.id, item]));
    }
    function primaryAcceptanceGap(checks) {
      const list = Array.isArray(checks) ? checks : [];
      return list.find((item) => item.severity === 'blocker' && item.ok !== true)
        || list.find((item) => item.ok !== true)
        || null;
    }
    function productionStageStatus(stage, byId) {
      const checks = stage.checks.map((id) => byId[id]).filter(Boolean);
      if (!checks.length) return { status: 'fail', label: '未检查' };
      const passed = checks.filter((item) => item.ok === true).length;
      if (passed === checks.length) return { status: 'pass', label: '已完成' };
      if (passed > 0) return { status: 'warning', label: '进行中' };
      return { status: 'fail', label: '未完成' };
    }
    function renderProductionOverview(payload) {
      const target = document.getElementById('production-overview');
      if (!target) return;
      const completion = payload?.completion || {};
      const summary = payload?.summary || {};
      const checks = payload?.checklist || [];
      const byId = checklistById(checks);
      const gap = primaryAcceptanceGap(checks);
      const actionHref = gap ? (ACCEPTANCE_ACTION_TARGETS[gap.id] || '#acceptance-card') : '#acceptance-card';
      const actionLabel = gap ? '去处理这一步' : '查看验收';
      const nextTitle = gap ? gap.label : (payload?.production_ready ? '生产验收已通过' : '暂无阻塞项');
      const nextBody = gap
        ? (gap.next_action || gap.detail || gap.description || '打开对应模块继续处理。')
        : (payload?.production_ready ? '真实生产证据已齐，可以保存最终验收产物。' : '继续刷新验收状态，确认是否还有外部证据缺口。');
      const stages = PRODUCTION_STAGES.map((stage) => {
        const stageStatus = productionStageStatus(stage, byId);
        return `
          <li>
            <a href="${escapeHtml(stage.href)}">
              <span class="pill ${acceptancePillClass(stageStatus.status)}">${escapeHtml(stageStatus.label)}</span>
              <strong>${escapeHtml(stage.label)}</strong>
              <small>${escapeHtml(stage.detail)}</small>
            </a>
          </li>`;
      }).join('');
      target.innerHTML = `
        <div class="production-overview-head">
          <div class="production-score">
            <span>生产完成度</span>
            <strong>${escapeHtml(completion.label || '0%')}</strong>
            <small>${escapeHtml(`${completion.passed || 0}/${completion.total || 0} 个硬性条件已完成，阻塞项 ${summary.blockers || 0} 个`)}</small>
          </div>
          <div class="production-next">
            <span>当前最该处理</span>
            <strong>${escapeHtml(nextTitle)}</strong>
            <p>${escapeHtml(nextBody)}</p>
          </div>
          <a class="production-action" href="${escapeHtml(actionHref)}">${escapeHtml(actionLabel)}</a>
        </div>
        <ul id="production-stage-list" class="production-stage-list">${stages}</ul>`;
    }
    function startupStatusText(status) {
      if (status === 'pass') return '已完成';
      if (status === 'warning') return '建议完善';
      return '必须处理';
    }
    function setCommandText(id, value, fallback) {
      const target = document.getElementById(id);
      if (!target) return;
      target.textContent = value || fallback || '等待生成命令';
    }
    function renderProductionStart(payload) {
      const summary = payload?.summary || {};
      const tokenState = payload?.token_state || {};
      const tokenCommands = payload?.token_commands || {};
      const commands = payload?.commands || {};
      const checklist = Array.isArray(payload?.checklist) ? payload.checklist : [];
      const nextSteps = Array.isArray(payload?.next_steps) ? payload.next_steps : [];
      document.getElementById('production-start-summary').innerHTML = [
        resultItem('启动状态', payload?.ready ? '可进入生产重启' : '仍有启动缺口'),
        resultItem('阻塞项', `${summary.blockers || 0} 个`),
        resultItem('控制台 Token', tokenState.control_api_token_required ? '已启用' : '未启用'),
        resultItem('OneBot Token', tokenState.onebot_token_required ? '已启用' : '未启用'),
        resultItem('OneBot 地址', summary.onebot_url || `ws://127.0.0.1:${DEFAULT_ONEBOT_WS_PORT}${DEFAULT_ONEBOT_WS_PATH}`),
        resultItem('AI 配置文件', summary.llm_provider_store || '.superbot/llm-provider.json')
      ].join('');
      document.getElementById('production-start-checklist').innerHTML = checklist.length ? checklist.map((item) => `
        <li>
          <span class="pill ${acceptancePillClass(item.status)}">${escapeHtml(startupStatusText(item.status))}</span>
          <strong>${escapeHtml(item.label)}</strong>
          <p>${escapeHtml(item.detail || item.description || '')}</p>
          ${item.ok ? '' : `<p>下一步：${escapeHtml(item.next_action || '')}</p>`}
        </li>`).join('') : '<li><strong>暂无启动检查</strong><p>刷新后会显示生产启动缺口。</p></li>';
      document.getElementById('startup-next-steps').innerHTML = nextSteps.length ? nextSteps.map((step) => `<li>${escapeHtml(step)}</li>`).join('') : '<li>暂无下一步，请刷新启动向导。</li>';
      setCommandText('startup-api-token-command', tokenCommands.api_token, '$env:SUPERBOT_API_TOKEN = "<填入强随机 token>"');
      setCommandText('startup-onebot-token-command', tokenCommands.onebot_token, '$env:SUPERBOT_ONEBOT_TOKEN = "<填入强随机 token>"');
      setCommandText('production-validate-command', commands.validate, '等待生成配置校验命令');
      setCommandText('production-start-command', commands.start, '等待生成生产重启命令');
      setCommandText('production-preflight-command', commands.preflight, '等待生成生产预检命令');
    }
    function missingFieldsText(fields) {
      const names = {
        api_base: '接口地址',
        api_key: '密钥',
        model: '模型',
        decision_url: '决策接口'
      };
      const list = Array.isArray(fields) ? fields : [];
      return list.length ? list.map((field) => names[field] || field).join('、') : '';
    }
    function providerStatusText(provider) {
      if (!provider || !provider.type) return '未配置';
      if (provider.valid || provider.configured) return '配置完整';
      const missing = missingFieldsText(provider.missing_fields);
      return missing ? `缺少 ${missing}` : '配置不完整';
    }
    function capabilityQueryUrl() {
      const params = new URLSearchParams();
      const q = document.getElementById('capability-query').value.trim();
      const framework = document.getElementById('capability-framework').value;
      const enabled = document.getElementById('capability-enabled').value;
      if (q) params.set('q', q);
      if (framework) params.set('framework', framework);
      if (enabled) params.set('enabled', enabled);
      params.set('limit', '100');
      return '/api/capabilities?' + params.toString();
    }
    function traceQueryUrl() {
      const params = new URLSearchParams();
      const stage = document.getElementById('trace-stage').value.trim();
      const q = document.getElementById('trace-query').value.trim();
      if (stage) params.set('stage', stage);
      if (q) params.set('q', q);
      params.set('limit', '80');
      params.set('redacted', 'true');
      return '/api/traces?' + params.toString();
    }
    function diagnosticsQueryUrl() {
      const params = new URLSearchParams();
      if (document.getElementById('diagnostics-production').checked) params.set('production', 'true');
      if (document.getElementById('diagnostics-strict').checked) params.set('strict', 'true');
      return '/api/diagnostics?' + params.toString();
    }
    function acceptanceEvidenceParams() {
      const form = document.getElementById('acceptance-evidence-form');
      const params = new URLSearchParams();
      if (!form) return params;
      const data = Object.fromEntries(new FormData(form).entries());
      for (const name of ['trigger_message', 'qq_group_id', 'qq_user_id', 'napcat_action_log']) {
        const value = String(data[name] || '').trim();
        if (value) params.set(name, value);
      }
      for (const value of asList(data.expect_capability_id)) params.append('expect_capability_id', value);
      for (const value of asList(data.napcat_action_screenshot)) params.append('napcat_action_screenshot', value);
      return params;
    }
    function urlWithParams(path, params) {
      const query = params && params.toString ? params.toString() : '';
      return query ? `${path}?${query}` : path;
    }
    function acceptanceStatusUrl() {
      return urlWithParams('/api/acceptance/status', acceptanceEvidenceParams());
    }
    function actionStatusUrl() {
      return urlWithParams('/api/actions/status', acceptanceEvidenceParams());
    }
    function renderAcceptanceEvidenceParamState() {
      const form = document.getElementById('acceptance-evidence-form');
      if (!form) return { supplied: 0, target: false };
      const params = acceptanceEvidenceParams();
      const supplied = Array.from(new Set(Array.from(params.keys()))).length;
      const hasTarget = params.has('qq_group_id') || params.has('qq_user_id');
      form.dataset.supplied = String(supplied);
      form.dataset.target = hasTarget ? 'ok' : 'missing';
      return { supplied, target: hasTarget };
    }
    function renderStatus(status) {
      const cap = status.capabilities || {};
      const scans = status.scanners || {};
      const app = status.app || {};
      const control = status.control || {};
      const stores = status.stores || {};
      const ws = status.onebot_ws || {};
      document.getElementById('status-grid').innerHTML = [
        metric('控制台', control.running ? labelFor('running') : labelFor('stopped'), control.api_token_required ? labelFor('token_required') : labelFor('open')),
        metric('机器人应用', app.started ? labelFor('started') : labelFor('not_started'), app.task_orchestrator_enabled ? labelFor('orchestrator_on') : labelFor('orchestrator_off')),
        metric('AI 供应商', app.llm_decision_provider_configured ? '已配置' : '未配置', app.llm_model || app.llm_provider_type || '等待配置'),
        metric('能力数量', `${cap.enabled || 0}/${cap.total || 0}`, '已启用 / 总数'),
        metric('扫描器', `${scans.enabled || 0}/${scans.configured || 0}`, '已启用 / 已配置'),
        metric('OneBot 在线', `${(status.connections || {}).total || 0}`, ws.configured ? labelFor('reverse_ws_enabled') : labelFor('reverse_ws_default'))
      ].join('');
      document.getElementById('onebot-url').value = oneBotUrl(status);
      const storeWarnings = Object.entries(stores).filter(([, value]) => value && value.configured && !value.writable).map(([name]) => name);
      if (storeWarnings.length) showNotice('这些存储文件不可写：' + storeWarnings.join(', '), 'error');
    }
    function renderLLMProvider(payload) {
      const provider = (payload && payload.provider) || {};
      const lastTest = (payload && payload.last_test) || null;
      const providerStatus = providerStatusText(provider);
      document.getElementById('llm-provider-summary').innerHTML = [
        providerItem('类型', labelFor(provider.type || 'openai_compatible')),
        providerItem('供应商', provider.name || '未命名'),
        providerItem('模型编号', provider.model || ''),
        providerItem('结构化输出', provider.json_mode ? '已开启' : '未开启')
      ].join('');
      document.getElementById('llm-provider-result-summary').innerHTML = [
        resultItem('接入状态', provider.valid || provider.configured ? '已接入' : providerStatus),
        resultItem('最近测试', lastTest?.decision_returned ? '已通过' : '未测试'),
        resultItem('调度生效', payload?.task_orchestrator_enabled ? '任务编排器已启用' : '任务编排器未启用'),
        resultItem('配置文件', payload?.store?.configured ? (payload.store.writable ? '可保存' : '不可写') : '仅内存'),
        resultItem('密钥状态', provider.api_key_configured || provider.token_configured ? (provider.api_key_preview || provider.token_preview || '已保存') : '未保存')
      ].join('');
      document.getElementById('llm-provider-name').value = provider.name || '';
      document.getElementById('llm-api-base').value = provider.api_base || '';
      document.getElementById('llm-model').value = provider.model || '';
      document.getElementById('llm-timeout').value = provider.timeout || 10;
      document.getElementById('llm-json-mode').checked = Boolean(provider.json_mode);
      document.getElementById('llm-api-key').value = '';
      const result = document.getElementById('llm-provider-result');
      if (!(provider.valid || provider.configured)) {
        result.textContent = providerStatus === '未配置'
          ? '尚未配置 AI 供应商。填写接口地址、密钥、模型编号后点击“保存供应商”。'
          : `AI 供应商配置不完整：${providerStatus}。补齐后再测试模型。`;
      } else if (lastTest?.decision_returned) {
        result.textContent = [
          'AI 供应商已配置，并且最近一次模型测试已通过。',
          `测试时间：${lastTest.created_at || '未知'}`,
          `模型编号：${lastTest.model || provider.model || '未记录'}`,
          lastTest.target_capability ? `模型选择能力：${lastTest.target_capability}` : '模型没有选择能力，属于安全的空路由结果。'
        ].join('\\n');
      } else {
        result.textContent = 'AI 供应商已配置，但还没有看到当前模型的成功测试记录。请输入一条测试消息后点击“测试模型”。';
      }
    }
    function renderLLMProviderTest(result) {
      const decision = result.decision || {};
      document.getElementById('llm-provider-result-summary').innerHTML = [
        resultItem('测试结果', result.ok ? '模型连接成功' : '测试失败'),
        resultItem('模型返回', decision.returned ? '已返回路由判断' : '未返回判断'),
        resultItem('调度状态', result.task_orchestrator_enabled ? '任务编排器已启用' : '任务编排器未启用'),
        resultItem('能力数量', result.capabilities_sent ? `${result.capabilities_sent} 个已启用能力` : '当前没有可用能力')
      ].join('');
      document.getElementById('llm-provider-result').textContent = [
        result.ok ? '模型连接成功，已返回路由判断。' : '模型测试失败，请检查接口地址、密钥、模型编号或网络。',
        result.capabilities_sent ? `本次发送了 ${result.capabilities_sent} 个已启用能力。` : '当前还没有可用能力，所以模型只能返回“不调用能力”。',
        decision.target_capability ? `模型选择能力：${decision.target_capability}` : '模型没有选择能力。',
        decision.reason ? `原因：${decision.reason}` : ''
      ].filter(Boolean).join('\\n');
    }
    function oneBotUrl(status) {
      const ws = (status && status.onebot_ws) || {};
      const hostValue = ws.host || window.location.hostname || '127.0.0.1';
      const host = hostValue === '0.0.0.0' || hostValue === '::' ? (window.location.hostname || '127.0.0.1') : hostValue;
      const port = Number(ws.port || ws.default_port || DEFAULT_ONEBOT_WS_PORT);
      const path = ws.path || ws.default_path || DEFAULT_ONEBOT_WS_PATH;
      const formattedHost = host.includes(':') && !host.startsWith('[') ? `[${host}]` : host;
      return `ws://${formattedHost}:${port}${path}`;
    }
    function renderCapabilities(payload) {
      const caps = payload.capabilities || [];
      const frameworks = new Set(caps.map((card) => card.framework).filter(Boolean));
      const frameworkSelect = document.getElementById('capability-framework');
      const selectedFramework = frameworkSelect.value;
      const existing = Array.from(frameworkSelect.options).slice(1).map((item) => item.value).join('|');
      const next = Array.from(frameworks).sort().join('|');
      if (existing !== next) {
        frameworkSelect.innerHTML = '<option value="">全部框架</option>' + Array.from(frameworks).sort().map((framework) => `<option value="${escapeHtml(framework)}">${escapeHtml(framework)}</option>`).join('');
        frameworkSelect.value = selectedFramework;
      }
      document.getElementById('capabilities').innerHTML = caps.length ? caps.map((c) => {
        const permissions = c.permissions && typeof c.permissions === 'object' ? Object.keys(c.permissions).length : 0;
        return `<tr data-capability-id="${escapeHtml(c.capability_id)}">
          <td>${escapeHtml(c.capability_id)}</td>
          <td>${escapeHtml(c.framework)}</td>
          <td><span class="pill ${c.enabled ? '' : 'off'}">${escapeHtml(c.enabled ? labelFor('enabled') : labelFor('disabled'))}</span></td>
          <td><select class="cap-risk">${optionList(RISK_LEVELS, c.risk_level)}</select></td>
          <td><select class="cap-delivery">${optionList(DELIVERY_MODES, c.delivery_mode)}</select></td>
          <td><select class="cap-confirm">${optionList(CONFIRMATION_POLICIES, c.confirmation_policy)}</select></td>
          <td>${escapeHtml(permissions)}</td>
          <td class="actions"><button class="cap-save" data-id="${escapeHtml(c.capability_id)}">保存</button><button class="cap-toggle" data-id="${escapeHtml(c.capability_id)}" data-enabled="${escapeHtml(!c.enabled)}">${c.enabled ? '停用' : '启用'}</button></td>
        </tr>`;
      }).join('') : '<tr><td colspan="8">暂无能力数据。先去“插件扫描器”配置外部框架目录，然后点击“扫描全部”。</td></tr>';
    }
    function capabilityGuideStatusText(status) {
      if (status === 'pass') return '已完成';
      if (status === 'warning') return '建议完善';
      return '必须处理';
    }
    function renderCapabilityGuide(payload) {
      const summary = payload?.summary || {};
      const risk = payload?.risk_summary || {};
      const checklist = Array.isArray(payload?.checklist) ? payload.checklist : [];
      const recommendations = Array.isArray(payload?.recommended_capabilities) ? payload.recommended_capabilities : [];
      document.getElementById('capability-guide-summary').innerHTML = [
        resultItem('能力总数', `${summary.total || 0} 个`),
        resultItem('已启用', `${summary.enabled || 0} 个`),
        resultItem('来源框架', `${summary.frameworks || 0} 个`),
        resultItem('高风险能力', `${summary.high_or_critical || 0} 个`),
        resultItem('需要主人', `${summary.owner_required || 0} 个`),
        resultItem('能力文件', summary.capability_store_writable ? '可保存' : '未配置或不可写')
      ].join('');
      document.getElementById('capability-guide-checklist').innerHTML = checklist.length ? checklist.map((item) => `
        <li>
          <span class="pill ${acceptancePillClass(item.status)}">${escapeHtml(capabilityGuideStatusText(item.status))}</span>
          <strong>${escapeHtml(item.label)}</strong>
          <p>${escapeHtml(item.detail || item.description || '')}</p>
          ${item.ok ? '' : `<p>下一步：${escapeHtml(item.next_action || '')}</p>`}
        </li>`).join('') : '<li><strong>暂无能力检查</strong><p>刷新后会显示能力启用状态。</p></li>';
      document.getElementById('capability-guide-recommendations').innerHTML = recommendations.length ? recommendations.map((item) => `
        <li>
          <strong>${escapeHtml(item.capability_id)}</strong>
          <div class="recommendation-meta">
            <span class="pill ${item.enabled ? '' : 'off'}">${escapeHtml(item.enabled ? '已启用' : '未启用')}</span>
            <span class="pill ${acceptancePillClass(item.risk_level === 'high' || item.risk_level === 'critical' ? 'warning' : 'pass')}">${escapeHtml(labelFor(item.risk_level || 'low'))}</span>
            <span class="pill warn">${escapeHtml(item.framework || '未知框架')}</span>
          </div>
          <p>${escapeHtml(item.reason || '')}</p>
          ${item.unavailable_reason ? `<p>不可用原因：${escapeHtml(item.unavailable_reason)}</p>` : ''}
        </li>`).join('') : '<li><strong>暂无推荐能力</strong><p>先扫描真实外部框架，能力会显示在这里。</p></li>';
    }
    function renderScanners(payload) {
      const scanners = payload.scanners || [];
      document.getElementById('scanners').innerHTML = scanners.length ? scanners.map((s) => `
        <tr>
          <td>${escapeHtml(s.framework)}</td><td>${escapeHtml(s.root_path)}</td><td><span class="pill ${s.enabled ? '' : 'off'}">${escapeHtml(s.enabled ? labelFor('enabled') : labelFor('disabled'))}</span></td>
          <td class="actions"><button class="scanner-run" data-framework="${escapeHtml(s.framework)}">扫描</button><button class="scanner-toggle" data-framework="${escapeHtml(s.framework)}" data-root="${escapeHtml(s.root_path)}" data-enabled="${escapeHtml(!s.enabled)}">${s.enabled ? '停用' : '启用'}</button></td>
        </tr>`).join('') : '<tr><td colspan="4">暂无扫描器。请选择框架并填写目录后保存。</td></tr>';
    }
    function renderPolicies(payload) {
      currentPolicies = payload.policies || {};
      const delivery = currentPolicies.delivery || {};
      const permissions = currentPolicies.permissions || {};
      document.getElementById('policy-delivery').innerHTML = optionList(POLICY_DELIVERY_MODES, delivery.default_mode || 'superbot_send');
      document.getElementById('policy-owners').value = asList(permissions.owners).join(', ');
      document.getElementById('policy-user-whitelist').value = asList(permissions.user_whitelist).join(', ');
      document.getElementById('policy-user-blacklist').value = asList(permissions.user_blacklist).join(', ');
      document.getElementById('policy-group-whitelist').value = asList(permissions.group_whitelist).join(', ');
      document.getElementById('policy-group-blacklist').value = asList(permissions.group_blacklist).join(', ');
      document.getElementById('policy-high-risk-owner').checked = permissions.high_risk_requires_owner !== false;
      document.getElementById('policy-overrides').value = JSON.stringify(delivery.overrides || {}, null, 2);
    }
    function renderConnections(payload) {
      const connections = payload.connections || [];
      document.getElementById('connections').innerHTML = connections.length ? connections.map((c) => `
        <tr>
          <td>${escapeHtml(c.self_id)}</td><td>${escapeHtml(c.remote_addr)}</td><td>${escapeHtml(c.connected_at)}</td><td>${escapeHtml(c.pending_api_calls)}</td><td>${escapeHtml(c.reconnects)}</td>
        </tr>`).join('') : '<tr><td colspan="5">暂无 OneBot 连接。请在 NapCat 中配置左上方的反向 WS 地址。</td></tr>';
      const selfIdInput = document.getElementById('onebot-self-id');
      if (!selfIdInput.value && connections[0]?.self_id) selfIdInput.value = connections[0].self_id;
    }
    function renderTraces(payload) {
      const traces = payload.traces || [];
      document.getElementById('traces').innerHTML = traces.length ? traces.slice().reverse().map((t) => `
        <tr>
          <td>${escapeHtml(t.stage)}</td><td>${escapeHtml(t.message)}</td><td>${escapeHtml(t.created_at || t.timestamp || '')}</td><td><code>${escapeHtml(JSON.stringify(t.data || {}))}</code></td>
        </tr>`).join('') : '<tr><td colspan="4">暂无运行日志。</td></tr>';
    }
    function renderDiagnostics(payload) {
      const summary = payload.summary || {};
      const items = payload.diagnostics || [];
      document.getElementById('diagnostics-summary').innerHTML = [
        metric('错误', summary.errors || 0),
        metric('警告', summary.warnings || 0),
        metric('信息', summary.info || 0)
      ].join('');
      document.getElementById('diagnostics').innerHTML = items.length ? items.map((item) => `
        <tr>
          <td><span class="pill ${item.level === 'error' ? 'error' : item.level === 'warning' ? 'warn' : ''}">${escapeHtml(labelFor(item.level))}</span></td>
          <td>${escapeHtml(item.code)}</td><td>${escapeHtml(item.message)}</td>
        </tr>`).join('') : '<tr><td colspan="3">没有诊断项，当前检查通过。</td></tr>';
    }
    function onebotGuideStatusText(status) {
      if (status === 'pass') return '已完成';
      if (status === 'warning') return '建议完善';
      return '未完成';
    }
    function renderOneBotGuide(payload) {
      const endpoint = payload.endpoint || {};
      const token = payload.token || {};
      const connections = payload.connections || {};
      const checklist = payload.checklist || [];
      const settings = payload.napcat_settings || [];
      const url = endpoint.local_url || endpoint.runtime_url || `ws://127.0.0.1:${DEFAULT_ONEBOT_WS_PORT}${DEFAULT_ONEBOT_WS_PATH}`;
      document.getElementById('onebot-guide-url').value = url;
      document.getElementById('onebot-guide-summary').innerHTML = [
        resultItem('接入地址', `${endpoint.port || DEFAULT_ONEBOT_WS_PORT}${endpoint.path || DEFAULT_ONEBOT_WS_PATH}`),
        resultItem('WS Token', token.required ? '已启用' : '未启用'),
        resultItem('真实连接', `${connections.real || 0} 个`),
        resultItem('接入状态', payload.ready ? '可进入验收' : '仍需处理')
      ].join('');
      document.getElementById('onebot-settings').innerHTML = settings.length ? settings.map((item) => `
        <div class="onebot-setting">
          <span>${escapeHtml(item.label)}</span>
          <strong>${escapeHtml(item.value)}</strong>
        </div>`).join('') : '<div class="onebot-setting"><span>状态</span><strong>等待加载</strong></div>';
      document.getElementById('onebot-guide-checklist').innerHTML = checklist.length ? checklist.map((item) => `
        <li>
          <span class="pill ${acceptancePillClass(item.status)}">${escapeHtml(onebotGuideStatusText(item.status))}</span>
          <strong>${escapeHtml(item.label)}</strong>
          <p>${escapeHtml(item.description || '')}</p>
          ${item.ok ? '' : `<p>下一步：${escapeHtml(item.next_action || '')}</p>`}
        </li>`).join('') : '<li><strong>暂无接入检查</strong><p>刷新后会显示 NapCat 接入状态。</p></li>';
      document.getElementById('onebot-guide-preview').textContent = JSON.stringify({
        endpoint: endpoint,
        token: {
          required: token.required,
          query_names: token.query_names || [],
          header_names: token.header_names || [],
          note: token.napcat_note || ''
        },
        connections: {
          total: connections.total || 0,
          real: connections.real || 0,
          smoke: connections.smoke || 0,
          real_self_ids: connections.real_self_ids || []
        },
        smoke_command: payload.smoke_command || '',
        next_steps: payload.next_steps || []
      }, null, 2);
    }
    function scannerGuideStatusText(status) {
      if (status === 'pass') return '可用';
      if (status === 'warning') return '待扫描';
      return '未就绪';
    }
    function renderScannerGuide(payload) {
      const summary = payload.summary || {};
      const frameworks = payload.frameworks || [];
      const checklist = payload.checklist || [];
      document.getElementById('scanner-guide-summary').innerHTML = [
        resultItem('支持框架', summary.supported || 0),
        resultItem('已配置', summary.configured || 0),
        resultItem('仓库外目录', summary.external_roots || 0),
        resultItem('已学习能力', summary.learned_frameworks || 0)
      ].join('');
      document.getElementById('scanner-guide-frameworks').innerHTML = frameworks.length ? frameworks.map((item) => `
        <tr>
          <td><strong>${escapeHtml(item.label || item.framework)}</strong><br><span class="muted">${escapeHtml(item.framework || '')}</span></td>
          <td><span class="pill ${acceptancePillClass(item.status)}">${escapeHtml(scannerGuideStatusText(item.status))}</span></td>
          <td><code>${escapeHtml(item.root_path || '未配置')}</code><br><span class="muted">${escapeHtml(item.root?.exists ? (item.root?.inside_workspace ? '仓库内目录' : '仓库外目录') : '目录未找到')}</span></td>
          <td>${escapeHtml(`${item.capabilities?.enabled || 0}/${item.capabilities?.total || 0}`)}</td>
          <td>${escapeHtml(item.next_action || item.hint || '')}</td>
        </tr>`).join('') : '<tr><td colspan="5">暂无扫描器数据。</td></tr>';
      document.getElementById('scanner-guide-checklist').innerHTML = checklist.length ? checklist.map((item) => `
        <li>
          <span class="pill ${acceptancePillClass(item.status)}">${escapeHtml(onebotGuideStatusText(item.status))}</span>
          <strong>${escapeHtml(item.label)}</strong>
          <p>${escapeHtml(item.description || '')}</p>
          ${item.ok ? '' : `<p>下一步：${escapeHtml(item.next_action || '')}</p>`}
        </li>`).join('') : '<li><strong>暂无扫描检查</strong><p>刷新后会显示框架目录状态。</p></li>';
      document.getElementById('scanner-guide-preview').textContent = JSON.stringify({
        summary: summary,
        ready: payload.ready,
        workspace_path: payload.workspace_path || '',
        last_scan: payload.last_scan || null,
        external_roots: frameworks.filter((item) => item.external_production_root).map((item) => ({
          framework: item.framework,
          root_path: item.root_path,
          capabilities: item.capabilities
        })),
        next_steps: payload.next_steps || [],
        note: payload.note || ''
      }, null, 2);
    }
    function policyGuideStatusText(status) {
      if (status === 'pass') return '已完成';
      if (status === 'warning') return '建议完善';
      return '必须处理';
    }
    function renderPolicyGuide(payload) {
      const summary = payload?.summary || {};
      const checklist = Array.isArray(payload?.checklist) ? payload.checklist : [];
      const currentPolicy = payload?.current_policy || {};
      const candidates = payload?.owner_candidates || {};
      document.getElementById('policy-guide-summary').innerHTML = [
        resultItem('主人 QQ', `${summary.owners || 0} 个`),
        resultItem('高风险确认', summary.high_risk_requires_owner ? '已开启' : '未开启'),
        resultItem('用户白名单', `${summary.user_whitelist || 0} 个`),
        resultItem('群白名单', `${summary.group_whitelist || 0} 个`),
        resultItem('策略文件', summary.policy_store_writable ? '可保存' : '未配置或不可写'),
        resultItem('策略状态', payload?.ready ? '可进入验收' : '仍需处理')
      ].join('');
      document.getElementById('policy-guide-checklist').innerHTML = checklist.length ? checklist.map((item) => `
        <li>
          <span class="pill ${acceptancePillClass(item.status)}">${escapeHtml(policyGuideStatusText(item.status))}</span>
          <strong>${escapeHtml(item.label)}</strong>
          <p>${escapeHtml(item.detail || item.description || '')}</p>
          ${item.ok ? '' : `<p>下一步：${escapeHtml(item.next_action || '')}</p>`}
        </li>`).join('') : '<li><strong>暂无策略检查</strong><p>刷新后会显示主人和高风险确认状态。</p></li>';
      document.getElementById('policy-guide-current').textContent = JSON.stringify({
        policy: currentPolicy,
        owner_candidates: {
          configured: candidates.configured || [],
          recent_users: candidates.recent_users || [],
          recent_groups: candidates.recent_groups || [],
          connected_self_ids: candidates.connected_self_ids || [],
          note: candidates.note || ''
        },
        next_steps: payload?.next_steps || []
      }, null, 2);
    }
    function acceptanceStatusText(status) {
      if (status === 'pass') return '已完成';
      if (status === 'warning') return '建议完善';
      if (status === 'pending') return '等待证据';
      return '缺失';
    }
    function acceptancePillClass(status) {
      if (status === 'pass') return '';
      if (status === 'warning') return 'warn';
      return 'error';
    }
    function actionStatusText(action) {
      if (!action) return '待检查';
      if (action.severity === 'warning') return '建议完善';
      if (action.status === 'pending') return '等待证据';
      return '必须处理';
    }
    function renderReadinessGaps(targetId, gaps, title, emptyText) {
      const target = document.getElementById(targetId);
      if (!target) return;
      const list = Array.isArray(gaps) ? gaps : [];
      target.dataset.state = list.length ? 'gap' : 'ok';
      if (!list.length) {
        target.innerHTML = `
          <div class="readiness-gap-head">
            <strong>${escapeHtml(title)}</strong>
            <span class="pill">已齐全</span>
            <p>${escapeHtml(emptyText)}</p>
          </div>`;
        return;
      }
      target.innerHTML = `
        <div class="readiness-gap-head">
          <strong>${escapeHtml(title)}</strong>
          <span class="pill warn">${escapeHtml(`${list.length} 项待补`)}</span>
          <p>这些不是密钥，也不是隐藏配置；它们是最终生产验收命令必须带上的真实外部证据参数。</p>
        </div>
        <ul class="readiness-gap-list">
          ${list.map((gap) => `
            <li>
              <strong>${escapeHtml(gap.label || gap.id || '验收参数缺口')}</strong>
              <p>${escapeHtml(gap.detail || '')}</p>
              ${gap.next_action ? `<p>下一步：${escapeHtml(gap.next_action)}</p>` : ''}
            </li>`).join('')}
        </ul>`;
    }
    function renderActionCenter(payload) {
      const summary = payload?.summary || {};
      const completion = payload?.completion || {};
      const actions = Array.isArray(payload?.actions) ? payload.actions : [];
      const readinessGaps = Array.isArray(payload?.readiness_gaps) ? payload.readiness_gaps : [];
      const top = payload?.top_action || actions[0] || null;
      document.getElementById('action-center-summary').innerHTML = [
        resultItem('生产完成度', completion.label || '0%'),
        resultItem('必须处理', `${summary.blockers || 0} 项`),
        resultItem('建议完善', `${summary.warnings || 0} 项`),
        resultItem('验收参数', readinessGaps.length ? `${readinessGaps.length} 项待补` : '已齐全'),
        resultItem('当前第一步', top ? top.label : (payload?.production_ready ? '生产验收已通过' : '等待检查')),
        resultItem('OneBot 地址', summary.onebot_url || `ws://127.0.0.1:${DEFAULT_ONEBOT_WS_PORT}${DEFAULT_ONEBOT_WS_PATH}`)
      ].join('');
      renderReadinessGaps(
        'action-center-readiness',
        readinessGaps,
        '最终验收参数缺口',
        '真实 self_id、框架 root、触发消息、QQ 目标和 NapCat raw log 参数已经准备完整。'
      );
      document.getElementById('action-center-list').innerHTML = actions.length ? actions.map((action) => {
        const context = Array.isArray(action.context) ? action.context : [];
        return `
          <li>
            <div class="action-meta">
              <span class="pill ${acceptancePillClass(action.status)}">${escapeHtml(actionStatusText(action))}</span>
              <span class="pill warn">${escapeHtml(action.target_label || action.source || '生产验收')}</span>
            </div>
            <strong>${escapeHtml(action.label)}</strong>
            <p>${escapeHtml(action.detail || action.reason || '')}</p>
            ${action.next_action ? `<p>下一步：${escapeHtml(action.next_action)}</p>` : ''}
            ${context.length ? `<div class="action-context">${context.map((item) => `<span>${escapeHtml(item)}</span>`).join('')}</div>` : ''}
            <a class="action-link" href="${escapeHtml(action.target || '#acceptance-card')}">去处理</a>
          </li>`;
      }).join('') : `
        <li>
          <div class="action-meta"><span class="pill">已完成</span></div>
          <strong>当前没有待处理行动项</strong>
          <p>如果你已经接入真实 NapCat、真实外部框架和真实 QQ 触发，可以进入生产验收做最终 verify。</p>
          <a class="action-link" href="#acceptance-card">查看生产验收</a>
        </li>`;
      const commands = Array.isArray(top?.commands) && top.commands.length
        ? top.commands
        : Object.entries(payload?.commands || {}).filter(([, value]) => value).map(([label, command]) => ({ label, command }));
      document.getElementById('action-center-commands').innerHTML = commands.length ? commands.map((item, index) => {
        const commandId = `action-center-command-${index}`;
        return `
        <div class="action-command">
          <div class="action-command-header">
            <span class="action-command-label">${escapeHtml(item.label || '命令')}</span>
            <button type="button" class="copy-command" data-copy-target="${commandId}">复制</button>
          </div>
          <code id="${commandId}">${escapeHtml(item.command || '')}</code>
        </div>`;
      }).join('') : '<div class="action-command"><div class="action-command-header"><span class="action-command-label">暂无命令</span></div><code>当前第一步需要人工配置或等待真实外部证据。</code></div>';
      document.getElementById('action-center-preview').textContent = JSON.stringify({
        production_ready: payload?.production_ready,
        completion: completion,
        summary: summary,
        top_action: top ? {
          id: top.id,
          label: top.label,
          target: top.target,
          next_action: top.next_action,
          context: top.context || []
        } : null,
        readiness_gaps: readinessGaps.map((gap) => ({
          id: gap.id || '',
          label: gap.label || '',
          required_for: gap.required_for || ''
        })),
        guide_status: payload?.guide_status || {},
        redacted: payload?.redacted === true,
        note: payload?.note || ''
      }, null, 2);
    }
    function acceptanceCommandItems(payload) {
      const runbook = payload?.runbook || {};
      const commands = runbook.commands || {};
      const artifactCommands = runbook.artifact_commands || {};
      const items = [
        ['start', '生产启动命令', commands.start],
        ['preflight', '生产预检并保存 JSON', artifactCommands.preflight || commands.preflight],
        ['smoke', '部署 smoke 并保存 JSON', artifactCommands.smoke || commands.smoke],
        ['onebot_smoke', 'OneBot smoke 并保存 JSON', artifactCommands.onebot_smoke || commands.onebot_smoke],
        ['external_evidence', '外部证据并保存 JSON', artifactCommands.external_evidence || commands.external_evidence],
        ['capture_before', '触发前 capture 并保存 JSON', artifactCommands.capture_before || commands.capture_before],
        ['napcat_action_log_baseline', '触发前复制 NapCat 基线', artifactCommands.napcat_action_log_baseline],
        ['capture_after', '触发后 capture 并保存 JSON', artifactCommands.capture_after || commands.capture_after],
        ['verify', '最终 verify 并保存 JSON', artifactCommands.verify || commands.verify],
      ];
      return items
        .map(([name, label, command]) => ({ name, label, command: String(command || '').trim() }))
        .filter((item) => item.command);
    }
    function acceptanceCommandPackageText(items) {
      const list = Array.isArray(items) ? items : [];
      return list.map((item, index) => [
        `# ${index + 1}. ${item.label}`,
        item.command
      ].join('\\n')).join('\\n\\n');
    }
    function renderAcceptanceCommandPackage(payload) {
      const target = document.getElementById('acceptance-command-package');
      if (!target) return;
      const items = acceptanceCommandItems(payload);
      if (!items.length) {
        target.innerHTML = '<div class="action-command"><div class="action-command-header"><span class="action-command-label">暂无命令</span></div><code>等待验收 runbook 加载，或先补齐生产启动参数。</code></div>';
        return;
      }
      const packageText = acceptanceCommandPackageText(items);
      const commandBlocks = items.map((item, index) => {
        const commandId = `acceptance-command-${index}`;
        return `
          <div class="action-command" data-command-name="${escapeHtml(item.name)}">
            <div class="action-command-header">
              <span class="action-command-label">${escapeHtml(item.label)}</span>
              <button type="button" class="copy-command" data-copy-target="${commandId}">复制</button>
            </div>
            <code id="${commandId}">${escapeHtml(item.command)}</code>
          </div>`;
      }).join('');
      target.innerHTML = `
        <div class="action-command" data-command-name="full_package">
          <div class="action-command-header">
            <span class="action-command-label">整包复制（按顺序，共 ${escapeHtml(items.length)} 条）</span>
            <button type="button" class="copy-command" data-copy-target="acceptance-command-package-all">复制整包</button>
          </div>
          <pre id="acceptance-command-package-all">${escapeHtml(packageText)}</pre>
        </div>
        ${commandBlocks}`;
    }
    function renderAcceptance(payload) {
      const completion = payload.completion || {};
      const summary = payload.summary || {};
      const artifacts = payload.artifacts || {};
      const checks = payload.checklist || [];
      const readinessGaps = Array.isArray(payload.readiness_gaps) ? payload.readiness_gaps : [];
      renderProductionOverview(payload);
      document.getElementById('acceptance-summary').innerHTML = [
        resultItem('完成度', completion.label || '0%'),
        resultItem('生产状态', payload.production_ready ? '可以验收发布' : '仍有缺口'),
        resultItem('阻塞项', `${summary.blockers || 0} 个`),
        resultItem('命令参数', readinessGaps.length ? `${readinessGaps.length} 项待补` : '已齐全'),
        resultItem('验收产物', artifacts.ok ? '已通过' : `${summary.failed_artifact_checks || 0} 项未过`)
      ].join('');
      renderReadinessGaps(
        'acceptance-readiness-gaps',
        readinessGaps,
        '最终验收命令还缺什么',
        '最终验收命令需要的真实外部证据参数已经齐全，可以继续按 runbook 执行。'
      );
      document.getElementById('acceptance-checklist').innerHTML = checks.length ? checks.map((item) => `
        <li>
          <span class="pill ${acceptancePillClass(item.status)}">${escapeHtml(acceptanceStatusText(item.status))}</span>
          <strong>${escapeHtml(item.label)}</strong>
          <p>${escapeHtml(item.detail || item.description || '')}</p>
          ${item.ok ? '' : `<p>下一步：${escapeHtml(item.next_action || '')}</p>`}
        </li>`).join('') : '<li><strong>暂无验收数据</strong><p>刷新后会显示生产缺口。</p></li>';
      const steps = (payload.runbook || {}).steps || [];
      document.getElementById('acceptance-runbook').innerHTML = steps.length ? steps.map((step) => `
        <tr>
          <td>${escapeHtml(step.order)}</td>
          <td>${escapeHtml(ACCEPTANCE_STEP_LABELS[step.name] || step.name)}</td>
          <td>${escapeHtml(ACCEPTANCE_KIND_LABELS[step.kind] || step.kind)}</td>
          <td>${escapeHtml(ACCEPTANCE_STEP_NOTES[step.name] || step.note || '')}</td>
        </tr>`).join('') : '<tr><td colspan="4">暂无验收步骤。</td></tr>';
      renderAcceptanceCommandPackage(payload);
      document.getElementById('acceptance-artifacts').textContent = JSON.stringify({
        artifact_dir: summary.artifact_dir,
        onebot_url: summary.onebot_url,
        completion: completion,
        readiness_gaps: readinessGaps.map((gap) => ({
          id: gap.id || '',
          label: gap.label || '',
          required_for: gap.required_for || ''
        })),
        command_package: acceptanceCommandItems(payload).map((item) => item.name),
        command_package_count: acceptanceCommandItems(payload).length,
        failed_artifact_checks: artifacts.failed_checks || [],
        verify_command: payload.runbook?.artifact_commands?.verify || '',
        token_note: payload.runbook?.token_note || ''
      }, null, 2);
    }
    function artifactLabel(name) {
      const labels = {
        preflight: '生产预检',
        smoke: '部署 smoke',
        onebot_smoke: 'OneBot smoke',
        external_evidence: '外部证据',
        capture_before: '触发前目录',
        capture_before_result: '触发前结果',
        napcat_action_log_baseline: 'NapCat 基线',
        capture_after: '触发后目录',
        capture_after_result: '触发后结果',
        capture_summary: '闭环摘要',
        wait_attempts: '等待记录',
        scan: '扫描结果',
        verify: '最终验收',
        readiness: '就绪检查'
      };
      return labels[name] || name;
    }
    function formatBytes(value) {
      if (value === undefined || value === null || value === '') return '-';
      const size = Number(value);
      if (!Number.isFinite(size)) return '-';
      if (size < 1024) return `${size} B`;
      if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
      return `${(size / 1024 / 1024).toFixed(1)} MB`;
    }
    function artifactPill(item) {
      if (!item || !item.exists) return '<span class="pill error">缺失</span>';
      const ok = item.payload?.ok ?? item.verified?.ok ?? item.ok;
      if (ok === true) return '<span class="pill">通过</span>';
      if (ok === false) return '<span class="pill error">未通过</span>';
      if (item.kind === 'directory') return '<span class="pill warn">目录</span>';
      return '<span class="pill warn">已保存</span>';
    }
    function artifactSummaryText(item) {
      const summary = item?.payload?.summary || item?.verified?.summary || item?.summary || {};
      if (summary.failed !== undefined) return `失败 ${summary.failed} / 总计 ${summary.total ?? '-'}`;
      if (summary.passed !== undefined) return `通过 ${summary.passed}，失败 ${summary.failed ?? 0}`;
      if (item?.child_count !== undefined) return `${item.child_count} 个文件`;
      if (item?.payload?.checks?.failed !== undefined) return `失败检查 ${item.payload.checks.failed}`;
      return item?.exists ? '已找到' : '等待生成';
    }
    function renderArtifacts(payload) {
      const summary = payload.summary || {};
      const acceptance = payload.acceptance || {};
      const readiness = payload.readiness || {};
      const latest = readiness.latest || {};
      const files = acceptance.files || [];
      const runs = readiness.runs || [];
      document.getElementById('artifact-summary').innerHTML = [
        resultItem('验收文件', `${summary.acceptance_existing_files || 0}/${summary.acceptance_files || 0}`),
        resultItem('验收失败项', summary.acceptance_failed_checks || 0),
        resultItem('就绪运行', summary.readiness_runs || 0),
        resultItem('最新就绪', latest.ok === true ? '通过' : latest.ok === false ? '未通过' : '暂无')
      ].join('');
      document.getElementById('acceptance-artifacts-list').innerHTML = files.length ? files.map((item) => `
        <tr>
          <td>${escapeHtml(artifactLabel(item.name))}</td>
          <td>${artifactPill(item)}</td>
          <td>${escapeHtml(item.kind === 'directory' ? artifactSummaryText(item) : formatBytes(item.size_bytes))}</td>
          <td><code>${escapeHtml(item.path || '')}</code></td>
        </tr>`).join('') : '<tr><td colspan="4">暂无验收产物。先按“生产验收”的步骤保存 JSON 文件。</td></tr>';
      document.getElementById('readiness-artifacts-list').innerHTML = runs.length ? runs.map((run, index) => `
        <tr>
          <td>${escapeHtml(index === 0 ? '最新运行' : `历史运行 ${index + 1}`)}</td>
          <td>${artifactPill(run)}</td>
          <td>${escapeHtml(artifactSummaryText(run))}</td>
          <td><code>${escapeHtml(run.run_dir || run.path || '')}</code></td>
        </tr>`).join('') : '<tr><td colspan="4">暂无 readiness 产物。运行 <code>superbot-readiness</code> 后会显示在这里。</td></tr>';
      document.getElementById('artifact-preview').textContent = JSON.stringify({
        note: payload.note || '',
        acceptance: {
          ok: acceptance.ok,
          artifact_dir: acceptance.artifact_dir,
          summary: acceptance.summary || {},
          failed_checks: acceptance.failed_checks || []
        },
        readiness_latest: latest ? {
          ok: latest.ok,
          run_dir: latest.run_dir,
          summary: latest.summary || {},
          failed_checks: (latest.checks || []).filter((item) => !item.ok && !item.skipped).slice(0, 8)
        } : null
      }, null, 2);
    }
    async function load() {
      const failures = (await Promise.all([
        loadDashboardSection('总览状态', async () => renderStatus(await json('/api/status')), (error) => renderSectionLoadError('总览状态', error, 'status-grid')),
        loadDashboardSection('运行诊断', async () => renderDiagnostics(await json(diagnosticsQueryUrl())), (error) => renderSectionLoadError('运行诊断', error, 'diagnostics-summary')),
        loadDashboardSection('生产启动向导', async () => renderProductionStart(await json('/api/startup/onboarding')), (error) => renderSectionLoadError('生产启动向导', error, 'production-start-summary')),
        loadDashboardSection('NapCat 接入向导', async () => renderOneBotGuide(await json('/api/onebot/onboarding')), (error) => renderSectionLoadError('NapCat 接入向导', error, 'onebot-guide-summary')),
        loadDashboardSection('框架扫描向导', async () => renderScannerGuide(await json('/api/scanners/onboarding')), (error) => renderSectionLoadError('框架扫描向导', error, 'scanner-guide-summary')),
        loadDashboardSection('能力启用向导', async () => renderCapabilityGuide(await json('/api/capabilities/onboarding')), (error) => renderSectionLoadError('能力启用向导', error, 'capability-guide-summary')),
        loadDashboardSection('安全策略向导', async () => renderPolicyGuide(await json('/api/policies/onboarding')), (error) => renderSectionLoadError('安全策略向导', error, 'policy-guide-summary')),
        loadDashboardSection('生产验收', async () => renderAcceptance(await json(acceptanceStatusUrl())), (error) => renderSectionLoadError('生产验收', error, 'acceptance-summary')),
        loadDashboardSection('下一步行动中心', async () => renderActionCenter(await json(actionStatusUrl())), (error) => renderSectionLoadError('下一步行动中心', error, 'action-center-summary')),
        loadDashboardSection('产物中心', async () => renderArtifacts(await json('/api/artifacts/status')), (error) => renderSectionLoadError('产物中心', error, 'artifact-summary')),
        loadDashboardSection('AI 供应商', async () => renderLLMProvider(await json('/api/llm/provider')), (error) => renderSectionLoadError('AI 供应商', error, 'llm-provider-result-summary')),
        loadDashboardSection('能力管理', async () => renderCapabilities(await json(capabilityQueryUrl())), (error) => renderSectionLoadError('能力管理', error, 'capabilities', 8)),
        loadDashboardSection('扫描器配置', async () => renderScanners(await json('/api/scanners')), (error) => renderSectionLoadError('扫描器配置', error, 'scanners', 4)),
        loadDashboardSection('策略配置', async () => renderPolicies(await json('/api/policies')), (error) => renderSectionLoadError('策略配置', error, 'policy-guide-summary')),
        loadDashboardSection('OneBot 连接', async () => renderConnections(await json('/api/connections')), (error) => renderSectionLoadError('OneBot 连接', error, 'connections', 5)),
        loadDashboardSection('运行日志', async () => renderTraces(await json(traceQueryUrl())), (error) => renderSectionLoadError('运行日志', error, 'traces', 4))
      ])).filter(Boolean);
      if (failures.length) {
        showNotice(`部分区块加载失败：${failures.map((item) => item.label).join('、')}。其它区块已继续加载。`, 'error');
      } else if (notice.textContent.startsWith('部分区块加载失败')) {
        showNotice('');
      }
    }
    async function loadConnectionsAndTraces() {
      const [connections, traces] = await Promise.all([json('/api/connections'), json(traceQueryUrl())]);
      renderConnections(connections);
      renderTraces(traces);
    }
    async function loadDiagnostics() {
      renderDiagnostics(await json(diagnosticsQueryUrl()));
    }
    async function loadOneBotGuide() {
      renderOneBotGuide(await json('/api/onebot/onboarding'));
    }
    async function loadScannerGuide() {
      renderScannerGuide(await json('/api/scanners/onboarding'));
    }
    async function loadProductionStart() {
      renderProductionStart(await json('/api/startup/onboarding'));
    }
    async function loadPolicyGuide() {
      renderPolicyGuide(await json('/api/policies/onboarding'));
    }
    async function loadCapabilityGuide() {
      renderCapabilityGuide(await json('/api/capabilities/onboarding'));
    }
    async function loadAcceptance() {
      renderAcceptance(await json(acceptanceStatusUrl()));
    }
    async function loadActionCenter() {
      renderActionCenter(await json(actionStatusUrl()));
    }
    async function loadArtifacts() {
      renderArtifacts(await json('/api/artifacts/status'));
    }
    async function toggleCapability(id, enabled) {
      await json('/api/capabilities/' + encodeURIComponent(id), { method: 'POST', body: JSON.stringify({ enabled }) });
      await load();
      showNotice('能力状态已更新。');
    }
    async function saveCapability(button) {
      const row = button.closest('tr');
      await json('/api/capabilities/' + encodeURIComponent(button.dataset.id), {
        method: 'POST',
        body: JSON.stringify({
          risk_level: row.querySelector('.cap-risk').value,
          delivery_mode: row.querySelector('.cap-delivery').value,
          confirmation_policy: row.querySelector('.cap-confirm').value
        })
      });
      await load();
      showNotice('能力配置已保存。');
    }
    async function scan(framework) {
      const result = await json('/api/scanners/' + encodeURIComponent(framework) + '/scan', { method: 'POST' });
      document.getElementById('scan-results').textContent = JSON.stringify(result, null, 2);
      await load();
      showNotice('扫描完成。');
    }
    async function scanAll() {
      const result = await json('/api/scanners/scan-all', { method: 'POST' });
      document.getElementById('scan-results').textContent = JSON.stringify(result, null, 2);
      await load();
      showNotice('全部扫描完成。');
    }
    async function toggleScanner(framework, rootPath, enabled) {
      await json('/api/scanners', {
        method: 'POST',
        body: JSON.stringify({ framework, root_path: rootPath, enabled })
      });
      await load();
      showNotice('扫描器已更新。');
    }
    function policyPayload() {
      let overrides = {};
      const rawOverrides = document.getElementById('policy-overrides').value.trim();
      if (rawOverrides) overrides = JSON.parse(rawOverrides);
      return {
        delivery: {
          default_mode: document.getElementById('policy-delivery').value,
          overrides
        },
        permissions: {
          owners: asList(document.getElementById('policy-owners').value),
          user_whitelist: asList(document.getElementById('policy-user-whitelist').value),
          user_blacklist: asList(document.getElementById('policy-user-blacklist').value),
          group_whitelist: asList(document.getElementById('policy-group-whitelist').value),
          group_blacklist: asList(document.getElementById('policy-group-blacklist').value),
          high_risk_requires_owner: document.getElementById('policy-high-risk-owner').checked
        }
      };
    }
    function onebotActionPayload(form) {
      const data = Object.fromEntries(new FormData(form).entries());
      const params = {};
      if (data.action === 'send_private_msg') params.user_id = data.target_id;
      if (data.action === 'send_group_msg') params.group_id = data.target_id;
      if (data.action === 'send_private_msg' || data.action === 'send_group_msg') params.message = data.message;
      return {
        self_id: data.self_id,
        action: data.action,
        params,
        confirm_send: document.getElementById('onebot-confirm-send').checked
      };
    }
    function confirmDangerousAction(message) {
      return typeof window.confirm === 'function' && window.confirm(message);
    }
    function isOneBotSendAction(action) {
      return action === 'send_private_msg' || action === 'send_group_msg';
    }
    function syncOneBotActionFields() {
      const action = document.getElementById('onebot-action').value;
      const isSend = isOneBotSendAction(action);
      const target = document.getElementById('onebot-target-id');
      const message = document.getElementById('onebot-message');
      const confirmSend = document.getElementById('onebot-confirm-send');
      target.disabled = !isSend;
      message.disabled = !isSend;
      confirmSend.disabled = !isSend;
      target.required = isSend;
      message.required = isSend;
      confirmSend.required = isSend;
      target.placeholder = action === 'send_group_msg' ? '群号（必填）' : action === 'send_private_msg' ? '用户 QQ（必填）' : '状态查询不需要目标';
      message.placeholder = isSend ? '要发送的测试消息（必填）' : '状态查询不需要消息';
      if (!isSend) {
        target.value = '';
        message.value = '';
        confirmSend.checked = false;
      }
    }
    function validateOneBotActionForm(form) {
      const payload = onebotActionPayload(form);
      const selfId = String(payload.self_id || '').trim();
      if (!selfId) {
        document.getElementById('onebot-self-id').focus();
        showNotice('请先填写机器人 self_id；连接成功后会自动填入。', 'error');
        return false;
      }
      if (!isOneBotSendAction(payload.action)) return true;
      const targetId = String(document.getElementById('onebot-target-id').value || '').trim();
      const message = String(document.getElementById('onebot-message').value || '').trim();
      if (!targetId) {
        document.getElementById('onebot-target-id').focus();
        showNotice(payload.action === 'send_group_msg' ? '发送群消息前必须填写群号。' : '发送私聊消息前必须填写用户 QQ。', 'error');
        return false;
      }
      if (!message) {
        document.getElementById('onebot-message').focus();
        showNotice('发送消息前必须填写测试消息内容。', 'error');
        return false;
      }
      if (!payload.confirm_send) {
        document.getElementById('onebot-confirm-send').focus();
        showNotice('发送消息前必须勾选“我确认要发送”。', 'error');
        return false;
      }
      return true;
    }
    function llmProviderPayload(form) {
      const data = Object.fromEntries(new FormData(form).entries());
      return {
        type: 'openai_compatible',
        name: String(data.name || '').trim(),
        api_base: String(data.api_base || '').trim(),
        api_key: String(data.api_key || '').trim(),
        model: String(data.model || '').trim(),
        timeout: Number(data.timeout || 10),
        json_mode: document.getElementById('llm-json-mode').checked
      };
    }
    function llmTestPayload() {
      const payload = llmProviderPayload(document.getElementById('llm-provider-form'));
      payload.message = document.getElementById('llm-test-message').value.trim() || 'superbot provider smoke test';
      return payload;
    }
    document.addEventListener('click', async (event) => {
      const capabilityButton = event.target.closest('.cap-toggle');
      if (capabilityButton) {
        await withBusy(capabilityButton, async () => {
          await toggleCapability(capabilityButton.dataset.id, capabilityButton.dataset.enabled === 'true');
        });
        return;
      }
      const capabilitySave = event.target.closest('.cap-save');
      if (capabilitySave) {
        await withBusy(capabilitySave, async () => { await saveCapability(capabilitySave); });
        return;
      }
      const scannerButton = event.target.closest('.scanner-run');
      if (scannerButton) {
        await withBusy(scannerButton, async () => { await scan(scannerButton.dataset.framework); });
        return;
      }
      const scannerToggle = event.target.closest('.scanner-toggle');
      if (scannerToggle) {
        await withBusy(scannerToggle, async () => {
          await toggleScanner(scannerToggle.dataset.framework, scannerToggle.dataset.root, scannerToggle.dataset.enabled === 'true');
        });
        return;
      }
      const scanAllButton = event.target.closest('#scan-all');
      if (scanAllButton) {
        await withBusy(scanAllButton, scanAll);
        return;
      }
      const refreshAll = event.target.closest('#refresh-all');
      if (refreshAll) {
        await withBusy(refreshAll, load);
        return;
      }
      const reloadPolicies = event.target.closest('#reload-policies');
      if (reloadPolicies) {
        await withBusy(reloadPolicies, async () => renderPolicies(await json('/api/policies')));
        return;
      }
      const refreshConnections = event.target.closest('#refresh-connections');
      if (refreshConnections) {
        await withBusy(refreshConnections, loadConnectionsAndTraces);
        return;
      }
      const refreshOneBotAction = event.target.closest('#refresh-onebot-action');
      if (refreshOneBotAction) {
        await withBusy(refreshOneBotAction, loadConnectionsAndTraces);
        return;
      }
      const refreshOneBotGuide = event.target.closest('#refresh-onebot-guide');
      if (refreshOneBotGuide) {
        await withBusy(refreshOneBotGuide, async () => {
          await Promise.all([loadOneBotGuide(), loadActionCenter()]);
        });
        return;
      }
      const refreshScannerGuide = event.target.closest('#refresh-scanner-guide');
      if (refreshScannerGuide) {
        await withBusy(refreshScannerGuide, async () => {
          await Promise.all([loadScannerGuide(), loadActionCenter()]);
        });
        return;
      }
      const refreshPolicyGuide = event.target.closest('#refresh-policy-guide');
      if (refreshPolicyGuide) {
        await withBusy(refreshPolicyGuide, async () => {
          await Promise.all([loadPolicyGuide(), loadActionCenter()]);
        });
        return;
      }
      const refreshCapabilityGuide = event.target.closest('#refresh-capability-guide');
      if (refreshCapabilityGuide) {
        await withBusy(refreshCapabilityGuide, async () => {
          await Promise.all([loadCapabilityGuide(), loadActionCenter()]);
        });
        return;
      }
      const refreshProductionStart = event.target.closest('#refresh-production-start');
      if (refreshProductionStart) {
        await withBusy(refreshProductionStart, async () => {
          await Promise.all([loadProductionStart(), loadActionCenter()]);
        });
        return;
      }
      const refreshActionCenter = event.target.closest('#refresh-action-center');
      if (refreshActionCenter) {
        await withBusy(refreshActionCenter, loadActionCenter);
        return;
      }
      const copyCommand = event.target.closest('.copy-command');
      if (copyCommand) {
        await copyCommandText(copyCommand.dataset.copyTarget);
        return;
      }
      const refreshLLMProvider = event.target.closest('#refresh-llm-provider');
      if (refreshLLMProvider) {
        await withBusy(refreshLLMProvider, async () => {
          renderLLMProvider(await json('/api/llm/provider'));
          await loadActionCenter();
        });
        return;
      }
      const refreshAcceptance = event.target.closest('#refresh-acceptance');
      if (refreshAcceptance) {
        await withBusy(refreshAcceptance, async () => {
          await Promise.all([loadAcceptance(), loadActionCenter()]);
        });
        return;
      }
      const clearAcceptanceEvidence = event.target.closest('#clear-acceptance-evidence');
      if (clearAcceptanceEvidence) {
        const form = document.getElementById('acceptance-evidence-form');
        if (form) form.reset();
        renderAcceptanceEvidenceParamState();
        await withBusy(clearAcceptanceEvidence, async () => {
          await Promise.all([loadAcceptance(), loadActionCenter()]);
          showNotice('验收参数已清空，本页已恢复按真实运行状态判断缺口。');
        });
        return;
      }
      const refreshArtifacts = event.target.closest('#refresh-artifacts');
      if (refreshArtifacts) {
        await withBusy(refreshArtifacts, async () => {
          await Promise.all([loadArtifacts(), loadActionCenter()]);
        });
        return;
      }
      const testLLMProvider = event.target.closest('#test-llm-provider');
      if (testLLMProvider) {
        await withBusy(testLLMProvider, async () => {
          const result = await json('/api/llm/provider/test', { method: 'POST', body: JSON.stringify(llmTestPayload()) });
          renderLLMProviderTest(result);
          await Promise.all([loadAcceptance(), loadActionCenter()]);
          showNotice('AI 供应商测试完成。');
        });
        return;
      }
      const clearLLMProvider = event.target.closest('#clear-llm-provider');
      if (clearLLMProvider) {
        if (!confirmDangerousAction('确认清空 AI 供应商配置？接口地址、模型编号和已保存密钥都会被清除。')) {
          showNotice('已取消清空 AI 供应商。');
          return;
        }
        await withBusy(clearLLMProvider, async () => {
          const result = await json('/api/llm/provider', { method: 'POST', body: JSON.stringify({ clear: true }) });
          renderLLMProvider(result);
          await loadActionCenter();
          showNotice('AI 供应商已清空。');
        });
        return;
      }
      const clearLLMSecret = event.target.closest('#clear-llm-secret');
      if (clearLLMSecret) {
        if (!confirmDangerousAction('确认清除已保存的 AI 密钥？接口地址和模型编号会保留，但模型调用会停止通过。')) {
          showNotice('已取消清除 AI 密钥。');
          return;
        }
        await withBusy(clearLLMSecret, async () => {
          const result = await json('/api/llm/provider', {
            method: 'POST',
            body: JSON.stringify({ type: 'openai_compatible', clear_api_key: true })
          });
          renderLLMProvider(result);
          await Promise.all([loadDiagnostics(), loadActionCenter()]);
          showNotice('AI 供应商密钥已清除，接口地址和模型编号已保留。');
        });
        return;
      }
      const copyOneBotUrl = event.target.closest('#copy-onebot-url');
      if (copyOneBotUrl) {
        const field = document.getElementById('onebot-url');
        field.select();
        if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(field.value);
        showNotice('OneBot WS 地址已复制。');
      }
      const copyOneBotGuideUrl = event.target.closest('#copy-onebot-guide-url');
      if (copyOneBotGuideUrl) {
        const field = document.getElementById('onebot-guide-url');
        field.select();
        if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(field.value);
        showNotice('NapCat 接入地址已复制。');
      }
    });
    document.getElementById('scanner-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      const submit = event.submitter || event.target.querySelector('button[type="submit"], button');
      await withBusy(submit, async () => {
        const data = Object.fromEntries(new FormData(event.target).entries());
        data.enabled = event.target.elements.enabled.checked;
        await json('/api/scanners', { method: 'POST', body: JSON.stringify(data) });
        event.target.reset();
        event.target.elements.enabled.checked = true;
        await load();
        showNotice('扫描器已保存。');
      });
    });
    document.getElementById('policy-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      const submit = event.submitter || event.target.querySelector('button[type="submit"], button');
      await withBusy(submit, async () => {
        const updated = await json('/api/policies', { method: 'POST', body: JSON.stringify(policyPayload()) });
        renderPolicies(updated);
        await Promise.all([loadPolicyGuide(), loadAcceptance(), loadActionCenter(), loadConnectionsAndTraces()]);
        showNotice('策略已保存。');
      });
    });
    document.getElementById('diagnostics-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      await withBusy(event.submitter, async () => {
        await Promise.all([loadDiagnostics(), loadActionCenter()]);
      });
    });
    document.getElementById('acceptance-evidence-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      const submit = event.submitter || event.target.querySelector('button[type="submit"], button');
      const state = renderAcceptanceEvidenceParamState();
      await withBusy(submit, async () => {
        await Promise.all([loadAcceptance(), loadActionCenter()]);
        showNotice(state.supplied ? '验收参数已应用，缺口和 runbook 已刷新。' : '未填写验收参数，仍按真实运行状态判断缺口。');
      });
    });
    document.getElementById('acceptance-evidence-form').addEventListener('input', () => {
      renderAcceptanceEvidenceParamState();
    });
    document.getElementById('onebot-action').addEventListener('change', syncOneBotActionFields);
    document.getElementById('onebot-action-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      const submit = event.submitter || event.target.querySelector('button[type="submit"], button');
      if (!validateOneBotActionForm(event.target)) return;
      await withBusy(submit, async () => {
        const result = await json('/api/onebot/action', { method: 'POST', body: JSON.stringify(onebotActionPayload(event.target)) });
        document.getElementById('onebot-action-result').textContent = JSON.stringify(result, null, 2);
        await Promise.all([loadConnectionsAndTraces(), loadActionCenter()]);
        showNotice('OneBot 动作已执行。');
      });
    });
    document.getElementById('llm-provider-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      const submit = event.submitter || event.target.querySelector('button[type="submit"], button');
      await withBusy(submit, async () => {
        const updated = await json('/api/llm/provider', { method: 'POST', body: JSON.stringify(llmProviderPayload(event.target)) });
        renderLLMProvider(updated);
        await Promise.all([loadDiagnostics(), loadActionCenter()]);
        showNotice('AI 供应商已保存。');
      });
    });
    document.getElementById('capability-filters').addEventListener('submit', async (event) => {
      event.preventDefault();
      await withBusy(event.submitter, async () => renderCapabilities(await json(capabilityQueryUrl())));
    });
    document.getElementById('trace-filters').addEventListener('submit', async (event) => {
      event.preventDefault();
      await withBusy(event.submitter, loadConnectionsAndTraces);
    });
    document.getElementById('auth-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      setControlToken(tokenInput.value);
      showNotice(controlToken ? 'Token 已保存。' : 'Token 已清空。');
      await load();
    });
    document.getElementById('clear-token').addEventListener('click', () => {
      setControlToken('');
      showNotice('Token 已清空。');
    });
    renderAcceptanceEvidenceParamState();
    syncOneBotActionFields();
    load();
  </script>
</body>
</html>""".replace(
        "__DEFAULT_ONEBOT_WS_URL__",
        default_onebot_url,
    ).replace(
        "__DEFAULT_ONEBOT_WS_PORT__",
        str(default_onebot_ws_port),
    ).replace(
        "__DEFAULT_ONEBOT_WS_PATH__",
        default_onebot_ws_path,
    )
