// The board is being moved onto Preact components one view at a time (issues #69 and #71). Until then
// legacy.js draws most of the page and reaches the components through `window.board`.
// This module runs before legacy.js (both are deferred, in page order), so `window.board` is ready for it.
import {html, render} from "/ui/lib.mjs";
import {ConfirmHost, confirmModal} from "/ui/components/Confirm.mjs";
import {Toasts, flash, showError, notify, askNotifications} from "/ui/components/Toasts.mjs";
import {Header, header} from "/board/components/Header.mjs";
import {Board, boardState} from "/board/components/Board.mjs";
import {Modal, show} from "/board/components/Modal.mjs";
import {loadDecisions} from "/board/components/Decisions.mjs";
import {specView} from "/board/components/Spec.mjs";
import {loadOutput, outputView} from "/board/components/Output.mjs";
import {rcaView} from "/board/components/Rca.mjs";
import {loadLessons} from "/board/components/Lessons.mjs";
import {loadAgents} from "/board/components/Agents.mjs";
import {aboutHtml, diffHtml, md} from "/board/markdown.mjs";

window.confirmModal = confirmModal;
window.board = {flash, showError, notify, askNotifications, header: patch => header.set(patch), state: patch => boardState.set(patch), modal: show, loadDecisions, spec: patch => specView.set(patch), loadOutput, output: patch => outputView.set(patch), rca: patch => rcaView.set(patch), loadLessons, loadAgents};
Object.assign(window, {md, diffHtml, aboutHtml});   // what the views still in legacy.js render with

render(html`<${Header} />`, document.getElementById("header"));
render(html`<${Board} />`, document.getElementById("board"));
render(html`<${Modal} onClose=${() => window.closeModal()} />`, document.getElementById("modal-root"));
render(html`<${ConfirmHost} /><${Toasts} />`, document.getElementById("components"));
