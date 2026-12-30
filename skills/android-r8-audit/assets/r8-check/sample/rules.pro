# Stand in for an app using Retrofit and Gson without calling a server.
# Keep these roots fixed so the only experimental variable is the list element.
-keep interface org.example.inventory.StoreApi { *; }
-keep,allowobfuscation class org.example.inventory.Catalog
-keep @interface retrofit2.http.GET { *; }
-keep @interface com.google.gson.annotations.SerializedName { *; }
