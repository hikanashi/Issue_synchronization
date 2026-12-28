"use client";

import React from "react";

/**
 * Safe Markdown subset renderer for customer request descriptions and comments.
 * Renders headings (###), checkboxes, bullet lists, inline images, and paragraphs
 * without using dangerouslySetInnerHTML (XSS-safe).
 */
export function MarkdownView({ content }: { content: string }) {
  const lines = (content || "").split("\n");

  const renderInline = (text: string): React.ReactNode[] => {
    const nodes: React.ReactNode[] = [];
    const pattern = /!\[([^\]]*)\]\((https?:\/\/[^\s)]+)\)|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g;
    let lastIndex = 0;
    let match: RegExpExecArray | null;

    while ((match = pattern.exec(text)) !== null) {
      if (match.index > lastIndex) {
        nodes.push(text.slice(lastIndex, match.index));
      }
      if (match[2]) {
        const alt = match[1] || "添付画像";
        const src = match[2];
        nodes.push(
          <a
            key={`${match.index}-img`}
            href={src}
            target="_blank"
            rel="noopener noreferrer"
            className="block my-2"
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={src}
              alt={alt}
              className="max-h-80 rounded-lg border border-slate-200 shadow-sm"
            />
          </a>
        );
      } else if (match[4]) {
        nodes.push(
          <a
            key={`${match.index}-link`}
            href={match[4]}
            target="_blank"
            rel="noopener noreferrer"
            className="text-blue-600 underline hover:text-blue-800"
          >
            {match[3]}
          </a>
        );
      }
      lastIndex = pattern.lastIndex;
    }

    if (lastIndex < text.length) {
      nodes.push(text.slice(lastIndex));
    }
    return nodes;
  };

  return (
    <div className="space-y-2 text-sm text-slate-800 leading-relaxed">
      {lines.map((line, idx) => {
        const trimmed = line.trim();
        if (!trimmed) {
          return <div key={idx} className="h-1" />;
        }
        if (trimmed.startsWith("### ")) {
          return (
            <h4
              key={idx}
              className="text-sm font-semibold text-slate-900 pt-2 border-b border-slate-100 pb-1"
            >
              {trimmed.slice(4)}
            </h4>
          );
        }
        if (trimmed.startsWith("## ")) {
          return (
            <h3 key={idx} className="text-base font-bold text-slate-900 pt-2">
              {trimmed.slice(3)}
            </h3>
          );
        }
        if (trimmed.startsWith("- [x] ") || trimmed.startsWith("- [ ] ")) {
          const checked = trimmed.startsWith("- [x] ");
          return (
            <div key={idx} className="flex items-center gap-2 pl-2">
              <input
                type="checkbox"
                checked={checked}
                readOnly
                className="rounded border-slate-300 text-blue-600"
              />
              <span>{renderInline(trimmed.slice(6))}</span>
            </div>
          );
        }
        if (trimmed.startsWith("- ")) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-2">
              <span className="text-slate-400">•</span>
              <div>{renderInline(trimmed.slice(2))}</div>
            </div>
          );
        }
        return (
          <p key={idx} className="whitespace-pre-wrap">
            {renderInline(line)}
          </p>
        );
      })}
    </div>
  );
}
