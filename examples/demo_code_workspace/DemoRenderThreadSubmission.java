// Public synthetic source used only by the offline E2E fixture.
package synthetic.perfsage.demo;

final class DemoRenderThreadSubmission {
    void submitForRenderThread(FrameState state) {
        if (!state.hasVisualChange()) {
            return;
        }
        queueBuffer(state);
    }

    private void queueBuffer(FrameState state) {
        // Synthetic BufferQueue boundary used to exercise source-backed advice.
    }

    interface FrameState {
        boolean hasVisualChange();
    }
}
