import com.google.gson.JsonElement;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;
import com.google.gson.JsonPrimitive;
import com.google.gson.reflect.TypeToken;
import java.io.File;
import java.io.IOException;
import java.lang.annotation.Annotation;
import java.lang.reflect.Type;
import java.net.URL;
import java.net.URLClassLoader;
import java.util.Collections;
import java.util.Map;
import okhttp3.MediaType;
import okhttp3.RequestBody;
import okhttp3.ResponseBody;
import okio.Buffer;
import retrofit2.Converter;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;

/** Offline JSON comparisons. Use a separate test classpath with the real converter dependencies. */
public final class EnumJsonProbe {
    private static final Annotation[] NONE = new Annotation[0];
    private static final MediaType JSON = MediaType.get("application/json; charset=utf-8");

    private static final class Codec {
        final Converter<Object, RequestBody> writer;
        final Converter<ResponseBody, Object> reader;

        Codec(Retrofit client, Type type) {
            writer = client.requestBodyConverter(type, NONE, NONE);
            reader = client.responseBodyConverter(type, NONE);
        }

        JsonElement encode(Object item) throws IOException {
            Buffer buffer = new Buffer();
            writer.convert(item).writeTo(buffer);
            return JsonParser.parseString(buffer.readUtf8());
        }

        @SuppressWarnings("deprecation")
        Object decode(JsonElement json) throws IOException {
            try (ResponseBody body = ResponseBody.create(JSON, json.toString())) {
                return reader.convert(body);
            }
        }

        String unknown(JsonElement json, boolean map) {
            Object result;
            try {
                result = decode(json);
            } catch (JsonParseException | IOException ex) {
                return "rejected:" + ex.getClass().getName();
            }
            if (result == null) return "null";
            if (map) {
                Map<?, ?> values = (Map<?, ?>) result;
                if (values.isEmpty()) return "dropped";
                require(values.size() == 1 && values.containsValue("test"), "unknown map value changed");
                result = values.keySet().iterator().next();
                if (result == null) return "null-key";
            }
            return "fallback-ordinal:" + ((Enum<?>) result).ordinal();
        }
    }

    private static void require(boolean ok, String reason) {
        if (!ok) throw new AssertionError(reason);
    }

    private static Type shape(Class<?> type, boolean map) {
        return map ? TypeToken.getParameterized(Map.class, type, String.class).getType() : type;
    }

    private static Object sample(Object entry, boolean map) {
        return map ? Collections.singletonMap(entry, "test") : entry;
    }

    /** Pass configured Retrofit instances for app-specific adapters. No HTTP calls are made. */
    public static String compare(Retrofit oldClient, Class<?> oldType, Retrofit newClient,
                                 Class<?> newType, boolean map, String unknown) throws IOException {
        Object[] left = oldType.getEnumConstants();
        Object[] right = newType.getEnumConstants();
        require(left != null && right != null && left.length > 0, "expected non-empty enums");
        require(left.length == right.length, "enum size changed");
        Codec before = new Codec(oldClient, shape(oldType, map));
        Codec after = new Codec(newClient, shape(newType, map));
        JsonElement extra = new JsonPrimitive(unknown);
        if (map) {
            com.google.gson.JsonObject obj = new com.google.gson.JsonObject();
            obj.addProperty(unknown, "test");
            extra = obj;
        }
        for (int i = 0; i < left.length; i++) {
            Enum<?> a = (Enum<?>) left[i];
            Enum<?> b = (Enum<?>) right[i];
            String pos = " at ordinal " + i;
            require(a.name().equals(b.name()), "name or order changed" + pos);
            Object oldValue = sample(a, map);
            Object newValue = sample(b, map);
            JsonElement original = before.encode(oldValue);
            JsonElement current = after.encode(newValue);
            require(!extra.equals(original) && !a.name().equals(unknown), "choose a new unknown token");
            require(oldValue.equals(before.decode(original)), "baseline round trip failed" + pos);
            require(original.equals(current), "outgoing JSON changed" + pos);
            require(newValue.equals(after.decode(original)), "old JSON read failed" + pos);
        }
        String oldResult = before.unknown(extra, map);
        String newResult = after.unknown(extra, map);
        require(oldResult.equals(newResult), "unknown token: " + oldResult + " -> " + newResult);
        return (map ? "keys" : "values") + "=" + left.length + " unknown=" + newResult;
    }

    private static URLClassLoader input(String path) throws Exception {
        File file = new File(path);
        if (!file.exists()) throw new IOException("missing input: " + file);
        return new URLClassLoader(new URL[]{file.toURI().toURL()}, EnumJsonProbe.class.getClassLoader());
    }

    private static Class<?> load(URLClassLoader loader, String name) throws Exception {
        Class<?> type = Class.forName(name, true, loader);
        require(type.getClassLoader() == loader, "target also found on parent classpath");
        return type;
    }

    public static void main(String[] args) throws Exception {
        boolean keys = args.length > 0 && args[0].equals("--map");
        int start = keys ? 1 : 0;
        if (args.length - start < 4 || (args.length - start) % 2 != 0) {
            throw new IllegalArgumentException("Usage: EnumJsonProbe [--map] OLD_JAR NEW_JAR OLD_TYPE NEW_TYPE ...");
        }
        Retrofit retrofit = new Retrofit.Builder().baseUrl("https://example.invalid/")
                .addConverterFactory(GsonConverterFactory.create()).build();
        try (URLClassLoader oldInput = input(args[start]);
             URLClassLoader newInput = input(args[start + 1])) {
            for (int i = start + 2; i < args.length; i += 2) {
                Class<?> oldType = load(oldInput, args[i]);
                Class<?> newType = load(newInput, args[i + 1]);
                String token = "__r8_unknown_fixture__";
                String result = compare(retrofit, oldType, retrofit, newType, false, token);
                if (keys) result += " " + compare(retrofit, oldType, retrofit, newType, true, token);
                System.out.println("PASS " + (i - start - 2) / 2 + " " + result);
            }
        }
    }
}
