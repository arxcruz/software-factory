import {html, render} from "/ui/lib.mjs";
import {App} from "/hub/components/App.mjs";

render(html`<${App} />`, document.getElementById("root"));
