// The Markdown in docs/ is written to be read on GitHub, so some pages link to files
// outside docs/, such as ../CONTRIBUTING.md or ../charts/opengovmail/values.yaml.
// Those files aren't part of the website, so this plugin points such links at the
// file on GitHub. Links between pages inside docs/ are left alone, and Docusaurus
// checks them.
const path = require('path');
const fs = require('fs');

const REPO_URL = 'https://github.com/OpenGovMail/OpenGovMail';
const BRANCH = 'main';

module.exports = function remarkGithubLinks({repoRoot}) {
  const docsDir = path.join(repoRoot, 'docs');
  return (tree, file) => {
    const pageDir = path.dirname(file.path);
    const walk = (node) => {
      if ((node.type === 'link' || node.type === 'image' || node.type === 'definition') && node.url) {
        const url = node.url;
        if (!/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(url) && !url.startsWith('#') && !url.startsWith('/')) {
          const [p, anchor] = url.split('#');
          const abs = path.resolve(pageDir, decodeURI(p));
          if (!abs.startsWith(docsDir + path.sep) && abs.startsWith(repoRoot + path.sep)) {
            const rel = path.relative(repoRoot, abs).split(path.sep).join('/');
            const kind = fs.existsSync(abs) && fs.statSync(abs).isDirectory() ? 'tree' : 'blob';
            node.url = `${REPO_URL}/${kind}/${BRANCH}/${rel}${anchor ? '#' + anchor : ''}`;
          }
        }
      }
      (node.children || []).forEach(walk);
    };
    walk(tree);
  };
};
