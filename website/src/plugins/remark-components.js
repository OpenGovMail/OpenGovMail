// The Markdown in docs/ is written to be read on GitHub, which can't run React. A page
// marks a part that the website shows as an interactive component instead:
//
//   <div data-website="EmailFlow">
//
//   ...what GitHub shows...
//
//   </div>
//
// This plugin replaces the div and everything in it with that component. The component
// must be listed in src/theme/MDXComponents.js. GitHub shows the div as a plain block.
const START = /^<div data-website="([A-Z][A-Za-z0-9]*)">$/;
const END = '</div>';

module.exports = function remarkComponents() {
  return (tree, file) => {
    const nodes = tree.children;
    for (let i = 0; i < nodes.length; i += 1) {
      const start = nodes[i].type === 'html' && nodes[i].value.trim().match(START);
      if (!start) continue;
      const end = nodes.findIndex((n, j) => j > i && n.type === 'html' && n.value.trim() === END);
      if (end < 0) {
        throw new Error(`${file.path}: <div data-website="${start[1]}"> has no closing </div>`);
      }
      nodes.splice(i, end - i + 1, {type: 'mdxJsxFlowElement', name: start[1], attributes: [], children: []});
    }
  };
};
