import { copy } from "./copy";

export type GuideStep = { id: string; selector: string; title: string; body: string };

export const feedGuideSteps: readonly GuideStep[] = [
  { id: "feeds", selector: ".feed-switch", ...copy.guide.feeds },
  { id: "search", selector: ".feed-search", ...copy.guide.search },
  { id: "news", selector: ".cards .card h2", ...copy.guide.news },
  { id: "analyze", selector: ".cards .card .card-analyze", ...copy.guide.analyze },
  { id: "favorite", selector: '.cards .card [data-guide="favorite"]', ...copy.guide.favorite },
  { id: "group", selector: ".cards .card .group-add > button", ...copy.guide.group },
  { id: "useful", selector: '.cards .card [data-guide="useful"]', ...copy.guide.useful },
  { id: "not-useful", selector: '.cards .card [data-guide="not-useful"]', ...copy.guide.notUseful },
  { id: "share", selector: '.cards .card [data-guide="share"]', ...copy.guide.share },
  { id: "menu", selector: ".menu-button", ...copy.guide.menu },
  { id: "profile", selector: ".avatar", ...copy.guide.profile },
];

export const insightGuideSteps: readonly GuideStep[] = [
  { id: "status", selector: ".analysis-progress", ...copy.guide.status },
  { id: "contents", selector: ".insight-toc-sections", ...copy.guide.contents },
  { id: "claims", selector: ".blocks .claim", ...copy.guide.claims },
  { id: "selection", selector: ".blocks .agent-text", ...copy.guide.selection },
  { id: "sources", selector: ".blocks .evidence", ...copy.guide.sources },
  { id: "chat", selector: ".insight-chat-head, .chat-reopen", ...copy.guide.chat },
  { id: "request", selector: ".toc-request", ...copy.guide.request },
  { id: "analyze", selector: ".analysis-start", ...copy.guide.analyze },
  { id: "favorite", selector: '[data-guide="favorite"]', ...copy.guide.favorite },
  { id: "group", selector: ".group-add > button", ...copy.guide.group },
  { id: "share", selector: '[data-guide="share"]', ...copy.guide.share },
  { id: "menu", selector: ".menu-button", ...copy.guide.menu },
];
