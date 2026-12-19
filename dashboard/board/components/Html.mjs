// Markup that is already a string (the spec's markdown, a diff, an approval card's explanation).
// The producers in markdown.mjs escape first; this only places the result.
import {html} from "/ui/lib.mjs";

export function Html({html: markup, tag = "div", ...rest}) {
  return html`<${tag} ...${rest} dangerouslySetInnerHTML=${{__html: markup}} />`;
}
