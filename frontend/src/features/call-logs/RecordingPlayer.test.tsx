import { fireEvent, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { renderPage } from "@/test/render";
import { RecordingPlayer } from "./RecordingPlayer";

describe("RecordingPlayer", () => {
  it("plays the recording without loading it first, and offers only what the person may do", () => {
    renderPage(<RecordingPlayer callId={101} seconds={125} can={{ download: false, delete: false }} />);
    const audio = screen.getByLabelText("Call recording") as HTMLAudioElement;
    expect(audio.tagName).toBe("AUDIO");
    expect(audio).toHaveAttribute("controls");
    expect(audio).toHaveAttribute("preload", "none");
    expect(audio.getAttribute("src")).toMatch(/^\/api\/call-logs\/101\/recording(\?|$)/);
    expect(screen.getByText("2:05 long")).toBeVisible();
    expect(screen.queryByRole("link", { name: /Download/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Delete recording/ })).not.toBeInTheDocument();
  });

  it("links to the download for those who may", () => {
    renderPage(<RecordingPlayer callId={101} seconds={5} can={{ download: true, delete: false }} />);
    const link = screen.getByRole("link", { name: /Download/ });
    expect(link.getAttribute("href")).toMatch(/^\/api\/call-logs\/101\/recording\/download/);
    expect(link).toHaveAttribute("download");
  });

  it("asks before deleting, and deletes only when confirmed", async () => {
    const deletes: string[] = [];
    server.use(
      http.delete("/api/call-logs/101/recording", ({ request }) => {
        deletes.push(request.method);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderPage(<RecordingPlayer callId={101} seconds={5} can={{ download: false, delete: true }} />);
    await user.click(screen.getByRole("button", { name: /Delete recording/ }));
    await screen.findByRole("alertdialog", { name: "Delete this recording?" });
    expect(deletes).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Keep it" }));
    expect(deletes).toEqual([]);
    await user.click(screen.getByRole("button", { name: /Delete recording/ }));
    await screen.findByRole("alertdialog");
    // While the question is open the page behind is hidden: this is its button.
    await user.click(screen.getByRole("button", { name: "Delete recording" }));
    await waitFor(() => expect(deletes).toEqual(["DELETE"]));
  });

  it("says it can't play, clears that when played again, and says it again on a second failure", () => {
    renderPage(<RecordingPlayer callId={101} seconds={5} can={{ download: false, delete: false }} />);
    const audio = screen.getByLabelText("Call recording");
    const message = "This recording can't be played.";
    expect(screen.queryByText(message)).not.toBeInTheDocument();
    fireEvent.error(audio);
    expect(screen.getByText(message)).toBeVisible();
    fireEvent.play(audio);
    expect(screen.queryByText(message)).not.toBeInTheDocument();
    fireEvent.error(audio);
    expect(screen.getByText(message)).toBeVisible();
  });
});
