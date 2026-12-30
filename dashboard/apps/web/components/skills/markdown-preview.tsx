import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Rendered Markdown preview for a Shared Agent Skill file (react-markdown + remark-gfm). */
export function MarkdownPreview({ content }: { content: string }) {
  return (
    <div className="skills-markdown min-w-0 break-words text-sm text-ink [&_a]:text-primary [&_a]:underline [&_blockquote]:border-l-2 [&_blockquote]:border-hairline [&_blockquote]:pl-3 [&_blockquote]:text-muted [&_code]:rounded [&_code]:bg-canvas [&_code]:px-1 [&_h1]:mb-2 [&_h1]:mt-4 [&_h1]:text-lg [&_h1]:font-semibold [&_h2]:mb-2 [&_h2]:mt-4 [&_h2]:text-base [&_h2]:font-semibold [&_h3]:mb-1.5 [&_h3]:mt-3 [&_h3]:text-sm [&_h3]:font-semibold [&_li]:ml-5 [&_li]:list-disc [&_ol_li]:list-decimal [&_p]:my-2 [&_pre]:my-2 [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-canvas [&_pre]:p-3 [&_table]:my-2 [&_table]:w-full [&_th]:border [&_th]:border-hairline [&_th]:p-1.5 [&_th]:text-left [&_td]:border [&_td]:border-hairline [&_td]:p-1.5">
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
    </div>
  );
}
