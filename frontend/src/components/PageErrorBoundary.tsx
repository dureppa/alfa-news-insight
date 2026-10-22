import { Component, type ReactNode } from "react";
import { copy } from "../copy";
import { RetryNotice } from "./RetryNotice";

type Props = { children: ReactNode };
type State = { failed: boolean };

export class PageErrorBoundary extends Component<Props, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  reset = () => {
    this.setState({ failed: false });
  };

  render() {
    if (this.state.failed) {
      return (
        <main className="page">
          <RetryNotice message={copy.pageFailed} onRetry={this.reset} />
        </main>
      );
    }
    return this.props.children;
  }
}
