import com.android.tools.r8.CompilationFailedException;
import com.android.tools.r8.Diagnostic;
import com.android.tools.r8.DiagnosticsHandler;
import com.android.tools.r8.Version;
import com.android.tools.r8.position.Position;
import com.android.tools.r8.position.TextPosition;
import com.android.tools.r8.position.TextRange;
import com.android.tools.r8.processkeeprules.ProcessKeepRules;
import com.android.tools.r8.processkeeprules.ProcessKeepRulesCommand;
import java.nio.file.Path;

// Use one JVM and a separate R8 validation command for each input.
final class ConsumerRules implements DiagnosticsHandler {
    private final int index;
    private boolean failed;

    private ConsumerRules(int index) {
        this.index = index;
    }

    private void report(String level, Diagnostic diagnostic) {
        Position position = diagnostic.getPosition();
        if (position instanceof TextRange) {
            position = ((TextRange) position).getStart();
        }
        int line = position instanceof TextPosition ? ((TextPosition) position).getLine() : 0;
        String message = diagnostic.getDiagnosticMessage().replace('\n', ' ').replace('\r', ' ');
        System.out.println(index + "\t" + level + "\t" + line + "\t" + message);
    }

    @Override public void error(Diagnostic diagnostic) {
        failed = true;
        report("error", diagnostic);
    }

    @Override public void warning(Diagnostic diagnostic) {
        report("warning", diagnostic);
    }

    @Override public void info(Diagnostic diagnostic) {
        report("info", diagnostic);
    }

    public static void main(String[] args) throws CompilationFailedException {
        System.out.println(Version.getVersionString());
        for (int index = 0; index < args.length; index++) {
            ConsumerRules diagnostics = new ConsumerRules(index);
            try {
                ProcessKeepRules.run(ProcessKeepRulesCommand.builder(diagnostics)
                        .setLibraryConsumerRuleValidation(true)
                        .addKeepRuleFiles(Path.of(args[index]))
                        .build());
            } catch (CompilationFailedException failure) {
                if (!diagnostics.failed) throw failure;
            }
        }
    }
}
