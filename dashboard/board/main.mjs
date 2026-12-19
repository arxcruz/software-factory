// The board is being moved onto Preact components one view at a time (issue #69's follow-up). Until then
// legacy.js draws most of the page and calls these through `window`.
import {html, render} from "/ui/lib.mjs";
import {ConfirmHost, confirmModal} from "/ui/components/Confirm.mjs";

window.confirmModal = confirmModal;
render(html`<${ConfirmHost} />`, document.getElementById("components"));
