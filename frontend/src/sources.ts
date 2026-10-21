export type DemoSource = {
  title: string;
  publishedAt: string;
  page: number;
  excerpt: string;
};

export const demoSources: Record<string, DemoSource> = {
  "money-market": {
    title: "Обзор денежного рынка (демо)",
    publishedAt: "10 октября 2026",
    page: 4,
    excerpt:
      "Жёсткая денежно-кредитная политика может дольше удерживать высокие ставки для корпоративных заёмщиков.",
  },
  disclosure: {
    title: "Комментарий по раскрытию (демо)",
    publishedAt: "1 октября 2026",
    page: 2,
    excerpt: "Общий комментарий о нефинансовой отчётности, без привязки к конкретной компании.",
  },
};
