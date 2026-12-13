import { Component } from "react";
import type { ReactNode } from "react";
import { Translation } from "react-i18next";
import { ErrorState } from "../shared/RegionStates";

export class RenderBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    return this.state.failed ? (
      <Translation>
        {(t) => (
          <ErrorState
            message={t("errors:render")}
            retry={() => window.location.reload()}
          />
        )}
      </Translation>
    ) : (
      this.props.children
    );
  }
}
