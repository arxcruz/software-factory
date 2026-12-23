// The board's page: it mounts the components, then app.mjs starts the poll.
import {html, render} from "/ui/lib.mjs";
import {ConfirmHost, confirmModal} from "/ui/components/Confirm.mjs";
import {Lock} from "/ui/components/Lock.mjs";
import {Toasts, flash, showError, notify, askNotifications} from "/ui/components/Toasts.mjs";
import {Header, header} from "/board/components/Header.mjs";
import {Board, boardState} from "/board/components/Board.mjs";
import {Modal, show} from "/board/components/Modal.mjs";
import {actions, start} from "/board/app.mjs";
import {installBusy} from "/board/busy.mjs";

// the components call the board's actions by name (window.*): they are put there once, from app.mjs
Object.assign(window, actions);
window.confirmModal = confirmModal;

installBusy();
render(html`<${Lock} />`, document.getElementById("lock"));
render(html`<${Header} />`, document.getElementById("header"));
render(html`<${Board} />`, document.getElementById("board"));
render(html`<${Modal} onClose=${() => actions.closeModal()} />`, document.getElementById("modal-root"));
render(html`<${ConfirmHost} /><${Toasts} />`, document.getElementById("components"));
start();
