import { Component } from "react";
import type { ReactNode } from "react";
import { Translation } from "react-i18next";
import { ErrorState, StatusFrame } from "../shared/RegionStates";

export class RenderBoundary extends Component<
  { children: ReactNode; fallback?: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (this.state.failed && this.props.fallback !== undefined) {
      return this.props.fallback;
    }
    return this.state.failed ? (
      <Translation>
        {(t) => (
          <StatusFrame>
            <ErrorState
              message={t("errors:render")}
              retry={() => window.location.reload()}
            />
          </StatusFrame>
        )}
      </Translation>
    ) : (
      this.props.children
    );
  }
}
