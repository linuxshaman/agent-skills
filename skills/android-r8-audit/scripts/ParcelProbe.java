import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.os.Parcel;
import android.os.Parcelable;

// Compile in a separate Android test harness. The fixture must not contain file descriptors.
@SuppressWarnings("deprecation")
public final class ParcelProbe {
    private static final String KEY = "parcel_probe";

    private ParcelProbe() {}

    // Use this separately when the typed read relies on the enclosing class.
    public static boolean creatorEnclosedBy(Class<?> type) throws ReflectiveOperationException {
        java.lang.reflect.Field field = type.getField("CREATOR");
        field.setAccessible(true);
        Parcelable.Creator<?> creator = (Parcelable.Creator<?>) field.get(null);
        return creator.getClass().getEnclosingClass() == type;
    }

    public static <T extends Parcelable> T bundle(
            Parcelable input, Class<T> expected, boolean typed) {
        Bundle source = new Bundle();
        source.putParcelable(KEY, input);
        Parcel data = Parcel.obtain();
        try {
            data.writeBundle(source);
            data.setDataPosition(0);
            Bundle copy = data.readBundle(expected.getClassLoader());
            Parcelable value = typed && Build.VERSION.SDK_INT >= 33
                    ? copy.getParcelable(KEY, expected) : copy.getParcelable(KEY);
            return checked(value, expected);
        } finally {
            data.recycle();
        }
    }

    public static <T extends Parcelable> T intent(
            Parcelable input, Class<T> expected, boolean typed) {
        Intent source = new Intent().putExtra(KEY, input);
        Parcel data = Parcel.obtain();
        try {
            source.writeToParcel(data, 0);
            data.setDataPosition(0);
            Intent copy = Intent.CREATOR.createFromParcel(data);
            copy.setExtrasClassLoader(expected.getClassLoader());
            Parcelable value = typed && Build.VERSION.SDK_INT >= 33
                    ? copy.getParcelableExtra(KEY, expected) : copy.getParcelableExtra(KEY);
            return checked(value, expected);
        } finally {
            data.recycle();
        }
    }

    private static <T> T checked(Object value, Class<T> expected) {
        if (value == null) throw new AssertionError("Missing " + expected.getName());
        return expected.cast(value);
    }
}
