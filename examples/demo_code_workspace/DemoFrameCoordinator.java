// Public synthetic source used only by the offline E2E fixture.
// It represents a real code-retrieval shape: a frame callback synchronously
// opens a configuration file before it can publish UI state.
package synthetic.perfsage.demo;

import java.io.FileInputStream;
import java.io.IOException;

final class DemoFrameCoordinator {
    private volatile ConfigSnapshot publishedSnapshot;

    void readConfigOnFrame() throws IOException {
        try (FileInputStream input = new FileInputStream("config.xml")) {
            publishedSnapshot = ConfigSnapshot.parse(input);
        }
    }

    static final class ConfigSnapshot {
        static ConfigSnapshot parse(FileInputStream input) throws IOException {
            return new ConfigSnapshot();
        }
    }
}
