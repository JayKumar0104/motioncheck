/**
 * Lead: contains a render error to the region that threw, so one panel's bug never blanks the workbench. The error
 * is shown in place (it is an application error, never a verification result), with a retry.
 */
import { Component, type ReactNode } from "react";
import { Button } from "../controls/controls";

interface Props {
  region: string;
  children: ReactNode;
}
interface State {
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error(`[workbench] ${this.props.region} failed to render:`, error);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="error-boundary" role="alert">
        <div className="error-boundary-title">{this.props.region}: application error</div>
        <div className="error-boundary-msg mono">{String(this.state.error.message || this.state.error)}</div>
        <div className="error-boundary-note">
          This is a Workbench display error, not a verification result. Verdicts are unaffected.
        </div>
        <Button onClick={() => this.setState({ error: null })}>Retry</Button>
      </div>
    );
  }
}
