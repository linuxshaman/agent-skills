package org.example.inventory;

import java.util.List;
import retrofit2.Call;
import retrofit2.http.GET;
import com.google.gson.annotations.SerializedName;

public interface StoreApi {
    @GET("catalog") Call<Catalog> list();
}
class Catalog {
    @SerializedName("products") List<Product> products;
}
class Product {
    @SerializedName("id") long id;
}
