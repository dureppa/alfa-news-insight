import { readFileSync } from "node:fs";
import { render } from "@testing-library/react";
import { expect, it } from "vitest";

it("keeps the welcome scroll canvas dark at both edges and restores the other pages", () => {
  const stylesheet = document.createElement("style");
  const file = decodeURIComponent(import.meta.url.slice("file://".length));
  const testsDir = file.slice(0, file.lastIndexOf("/"));
  const frontendDir = testsDir.slice(0, testsDir.lastIndexOf("/"));
  const appStyles = readFileSync(`${frontendDir}/src/styles.css`, "utf8");
  const pageStyles = readFileSync(`${frontendDir}/src/pages/welcome.css`, "utf8");
  stylesheet.textContent = `${appStyles}\n${pageStyles}`;
  document.head.append(stylesheet);
  const background = () => [
    getComputedStyle(document.documentElement).backgroundColor,
    getComputedStyle(document.body).backgroundColor,
  ];
  const normalBackground = background();
  const normalOverscroll = getComputedStyle(document.documentElement).getPropertyValue(
    "overscroll-behavior-y",
  );
  const view = render(<div className="welcome">News Insight</div>);
  try {
    expect(background()).toEqual(["rgb(4, 4, 5)", "rgb(4, 4, 5)"]);
    expect(
      getComputedStyle(document.documentElement).getPropertyValue("overscroll-behavior-y"),
    ).toBe("none");
    expect(getComputedStyle(document.body).getPropertyValue("overscroll-behavior-y")).toBe("none");
    view.unmount();
    expect(background()).toEqual(normalBackground);
    expect(
      getComputedStyle(document.documentElement).getPropertyValue("overscroll-behavior-y"),
    ).toBe(normalOverscroll);
  } finally {
    view.unmount();
    stylesheet.remove();
  }
});
