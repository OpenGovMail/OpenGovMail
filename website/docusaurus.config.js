// @ts-check
// Builds the documentation website from ../docs. The site is published to GitHub
// Pages by .github/workflows/docs-site.yml.
//
// There is no list of pages here on purpose. The sidebar follows the folders and
// files in docs/, so a page that is added, renamed or removed shows up on the site
// without a change here. docs/README.md is the docs home page.
const path = require('path');
const {themes: prismThemes} = require('prism-react-renderer');
const remarkGithubLinks = require('./src/plugins/remark-github-links');
const remarkComponents = require('./src/plugins/remark-components');

const REPO_ROOT = path.resolve(__dirname, '..');
const DOCS_DIR = path.join(REPO_ROOT, 'docs');
const REPO_URL = 'https://github.com/OpenGovMail/OpenGovMail';

// Sidebar labels for the folders in docs/.
const CATEGORY_LABELS = {
  concepts: 'Concepts',
  'how-to': 'How-to guides',
  reference: 'Reference',
  'user-guide': 'User guide',
  project: 'Project notes',
  'thunderbird-oauth-example': 'Thunderbird OAuth example',
};

// Top-level order of the sidebar. Pages and folders not listed here go at the end.
const ORDER = [
  'README', 'quickstart', 'installation-guide', 'concepts', 'how-to', 'user-guide',
  'reference', 'troubleshooting', 'glossary', 'FEATURE_LIST', 'style-guide', 'project',
  'thunderbird-oauth-example',
];
const DOC_LABELS = {README: 'Introduction', troubleshooting: 'Troubleshooting', FEATURE_LIST: 'Feature list'};

// Relabels the folders and sorts the top level of the generated sidebar.
function arrange(items, top) {
  const out = items.map((item) => {
    if (item.type === 'category') {
      const first = item.link && item.link.id ? item.link.id : (item.items[0] && item.items[0].id) || '';
      const dir = first.split('/')[0] || item.label;
      return {...item, label: CATEGORY_LABELS[dir] || item.label, items: arrange(item.items, false), key: dir};
    }
    if (item.type === 'doc' && DOC_LABELS[item.id]) return {...item, label: DOC_LABELS[item.id]};
    return item;
  });
  if (top) {
    const rank = (i) => {
      const r = ORDER.indexOf(i.key || i.id);
      return r === -1 ? ORDER.length : r;
    };
    out.sort((a, b) => rank(a) - rank(b));
  }
  return out.map(({key, ...rest}) => rest);
}

/** @type {import('@docusaurus/types').Config} */
module.exports = {
  title: 'OpenGovMail',
  tagline: 'A self-hosted email and collaboration platform, installed with one Helm chart.',
  favicon: 'img/logo.png',
  url: 'https://opengovmail.github.io',
  baseUrl: '/OpenGovMail/',
  organizationName: 'OpenGovMail',
  projectName: 'OpenGovMail',
  trailingSlash: false,

  // Every link inside docs/ must point to a page that exists, so a broken link fails
  // the build. Anchors only warn, as some pages link to footnote anchors.
  onBrokenLinks: 'throw',
  onBrokenAnchors: 'warn',
  i18n: {defaultLocale: 'en', locales: ['en']},

  markdown: {
    // The pages are CommonMark written to read well on GitHub, with placeholders such
    // as <your-domain>, so .md files are parsed as Markdown, not MDX.
    format: 'detect',
    mermaid: true,
    hooks: {onBrokenMarkdownLinks: 'throw'},
  },

  themes: [
    '@docusaurus/theme-mermaid',
    // Search is built into the site, so readers' searches don't go to another host.
    [
      require.resolve('@easyops-cn/docusaurus-search-local'),
      {hashed: true, docsDir: DOCS_DIR, indexBlog: false, highlightSearchTermsOnTargetPage: true},
    ],
  ],

  presets: [
    [
      'classic',
      /** @type {import('@docusaurus/preset-classic').Options} */
      ({
        docs: {
          path: DOCS_DIR,
          routeBasePath: 'docs',
          sidebarPath: require.resolve('./sidebars.js'),
          editUrl: ({docPath}) => `${REPO_URL}/edit/main/docs/${docPath}`,
          // Links from docs/ to files outside it, such as ../CONTRIBUTING.md, point to
          // the file on GitHub. This runs before Docusaurus resolves links.
          // Parts of a page marked for the website show as interactive components.
          beforeDefaultRemarkPlugins: [[remarkGithubLinks, {repoRoot: REPO_ROOT}], remarkComponents],
          async sidebarItemsGenerator({defaultSidebarItemsGenerator, ...args}) {
            return arrange(await defaultSidebarItemsGenerator(args), true);
          },
        },
        blog: false,
        theme: {
          // The fonts are bundled into the site, so readers' browsers don't contact Google Fonts.
          customCss: [
            require.resolve('@fontsource-variable/inter/index.css'),
            require.resolve('@fontsource-variable/jetbrains-mono/index.css'),
            require.resolve('@fontsource-variable/fraunces/index.css'),
            require.resolve('@fontsource-variable/fraunces/wght-italic.css'),
            require.resolve('./src/css/custom.css'),
          ],
        },
      }),
    ],
  ],

  themeConfig:
    /** @type {import('@docusaurus/preset-classic').ThemeConfig} */
    ({
      image: 'img/logo.png',
      colorMode: {defaultMode: 'light', respectPrefersColorScheme: false},
      navbar: {
        title: 'OpenGovMail',
        logo: {alt: 'OpenGovMail logo', src: 'img/logo.png'},
        items: [
          {to: '/docs/quickstart', label: 'Quickstart', position: 'left', activeBaseRegex: '/docs/quickstart$'},
          {to: '/docs/installation-guide', label: 'Install', position: 'left', activeBaseRegex: '/docs/installation-guide$'},
          {to: '/docs', label: 'Docs', position: 'left', activeBaseRegex: '/docs/(?!quickstart$|installation-guide$|user-guide)'},
          {to: '/docs/user-guide', label: 'User guide', position: 'left', activeBaseRegex: '/docs/user-guide'},
          {href: REPO_URL, label: 'GitHub', position: 'right'},
        ],
      },
      footer: {
        style: 'light',
        links: [
          {
            title: 'Docs',
            items: [
              {label: 'Quickstart', to: '/docs/quickstart'},
              {label: 'Installation guide', to: '/docs/installation-guide'},
              {label: 'User guide', to: '/docs/user-guide'},
            ],
          },
          {
            title: 'Community',
            items: [
              {label: 'GitHub', href: REPO_URL},
              {label: 'Slack', href: 'https://join.slack.com/t/lsflk/shared_invite/zt-4ddz9zqnn-8lnG12b9Ty1Pclnx_hdIwA'},
            ],
          },
        ],
        copyright: 'Copyright © Lanka Software Foundation. Licensed under the Apache License 2.0.',
      },
      tableOfContents: {minHeadingLevel: 2, maxHeadingLevel: 3},
      prism: {
        theme: prismThemes.oneLight,
        darkTheme: prismThemes.oneDark,
        additionalLanguages: ['bash', 'yaml', 'json'],
      },
      mermaid: {theme: {light: 'neutral', dark: 'dark'}},
    }),
};
