package android.view;

import java.io.FileInputStream;
import java.io.IOException;

final class StateStore {
    byte[] loadState() {
        try (FileInputStream input = new FileInputStream("/data/system/public_state.bin")) {
            return input.readAllBytes();
        } catch (IOException error) {
            return new byte[0];
        }
    }
}
