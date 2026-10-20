package android.view;

final class FrameCoordinator {
    private final StateStore stateStore = new StateStore();

    void prepareFrame() {
        stateStore.loadState();
        drawFrame();
    }

    private void drawFrame() {
    }
}
