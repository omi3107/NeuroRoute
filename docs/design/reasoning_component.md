# Reference

<page url="/components/web-search">
# Web Search

**Category**: pro component
**URL**: https://www.boardui.com/components/web-search
**Install**: `npx boardui@latest add web-search`
**MCP server**: `npx -y boardui@latest mcp`
> The research counterpart to Task List: where that one logs the work an agent did, this logs where it went. Each step is a query it ran or a page it opened, and a step that found something branches once more into its sources, shown as overlapping site marks so a Reddit thread reads as one without anybody parsing a domain.

***

This is a BoardUI Pro component: installing the source requires a license (https://www.boardui.com/pricing). With a license active, the install command and MCP work like free items.

## Usage

```tsx
"use client";

import { RiGlobalLine } from "@remixicon/react";
import { WebSearch } from "@/components/application/web-search/web-search";

const steps = [
  { label: "Ran 3 searches", icon: RiGlobalLine },
  {
    label: "Searched X for",
    query: "react component library pricing",
    brand: "x",
    meta: "7 posts",
  },
  {
    label: "Component library pricing",
    icon: RiGlobalLine,
    meta: "5 results",
    sources: [
      {
        title: "Tailwind UI vs building your own",
        domain: "www.reddit.com",
        brand: "reddit",
        href: "https://www.reddit.com",
      },
    ],
  },
];

export function Example() {
  return <WebSearch steps={steps} />;
}
```

</page>
