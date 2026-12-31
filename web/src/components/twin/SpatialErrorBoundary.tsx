"use client";

import React from "react";

interface Props {
  children: React.ReactNode;
  onFallbackTo2D?: () => void;
  resetKey?: string;
}

interface State {
  hasError: boolean;
  message: string;
}

export default class SpatialErrorBoundary extends React.Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: Error): State {
    return {
      hasError: true,
      message: error?.message || "空間ビューの初期化中にエラーが発生しました。",
    };
  }

  componentDidUpdate(prevProps: Props) {
    if (prevProps.resetKey !== this.props.resetKey && this.state.hasError) {
      this.setState({ hasError: false, message: "" });
    }
  }

  componentDidCatch(error: Error) {
    console.error("SpatialErrorBoundary caught:", error);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex h-full flex-col items-center justify-center gap-3 bg-slate-950 p-6 text-center">
          <div className="text-sm font-bold text-amber-300">空間ビューを表示できませんでした</div>
          <p className="max-w-sm text-xs text-slate-400">{this.state.message}</p>
          <div className="flex gap-2">
            {this.props.onFallbackTo2D && (
              <button
                onClick={() => {
                  this.setState({ hasError: false, message: "" });
                  this.props.onFallbackTo2D?.();
                }}
                className="rounded-xl bg-sky-500 px-4 py-2 text-xs font-bold text-slate-950"
              >
                2D編集モードで開く
              </button>
            )}
            <button
              onClick={() => this.setState({ hasError: false, message: "" })}
              className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-semibold text-slate-200"
            >
              再試行
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
