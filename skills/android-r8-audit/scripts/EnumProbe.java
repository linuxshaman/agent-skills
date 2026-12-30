import java.lang.annotation.Annotation;
import java.lang.reflect.Field;
import java.lang.reflect.Method;

// Compile separately from the app. A direct reference could change what R8 retains.
public final class EnumProbe {
    private static String escape(String text) {
        return text.replace("\\", "\\\\").replace("\t", "\\t")
                .replace("\r", "\\r").replace("\n", "\\n");
    }

    private static <T extends Enum<T>> void check(
            Class<T> type, int index, Class<? extends Annotation> annotation) throws Exception {
        T[] items = type.getEnumConstants();
        if (items == null) throw new IllegalArgumentException("Expected an enum: " + type);
        Method read = annotation == null ? null : annotation.getDeclaredMethod("value");
        if (read != null) read.setAccessible(true);

        // A class can have no constants. Keep a row for it in the comparison.
        System.out.println("enum\t" + index + "\t" + items.length);
        for (int ordinal = 0; ordinal < items.length; ordinal++) {
            T item = items[ordinal];
            String name = item.name();
            if (Enum.valueOf(type, name) != item || item.ordinal() != ordinal) {
                throw new AssertionError("Inconsistent enum entry: " + name);
            }
            String row = ordinal + "\t" + escape(name);
            if (read != null) {
                Field field = type.getField(name);
                field.setAccessible(true);
                if (field.get(null) != item) throw new AssertionError("Wrong field: " + name);
                Annotation value = field.getAnnotation(annotation);
                if (value == null) throw new AssertionError("Missing annotation on " + field);
                row += "\t" + escape((String) read.invoke(value));
            }
            System.out.println(row);
        }
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    public static void main(String[] args) throws Exception {
        int first = 0;
        Class<? extends Annotation> annotation = null;
        if (args.length >= 2 && args[0].equals("--serialized-name")) {
            annotation = Class.forName(args[1]).asSubclass(Annotation.class);
            first = 2;
        }
        if (args.length <= first || args[first].startsWith("--")) {
            throw new IllegalArgumentException("Usage: EnumProbe [--serialized-name TYPE] ENUM...");
        }
        for (int i = first; i < args.length; i++) {
            Class type = Class.forName(args[i]);
            check(type, i - first, annotation);
        }
    }
}
