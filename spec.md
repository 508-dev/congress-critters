This app allows users to visualize relationships between corporations and USA congresspeople. The app is provided with processed datasets in parquet and csv formats. The app turns these processed datasets into useful and enlightening plots.

The data should be represented primarily as a graph. Nodes are congresspeople or companies. Edges are events that connect a congressperson and company - for example, a congressperson buying a corporation's stock would be represented by an edge. There can be multiple events that connect a congressperson and a company, this should be represented via some property of the edge - thickness, color, or similar. 

The dataset is roughly 250mb. If possible, we want to avoid sending this entire dataset to the client, so plotly's Dash product is being used with the assumption that this allows server-side rendering of charts. If this doesn't actually allow saving data sent to the client, it should be mentioned before app creation, and other strategies should be investigated.

The user should have some rudimentary controls to allow interacting with the data. Perhaps filters for state, district, company, or congressperson. Furthermore, there are datasets representing different methodologies. The user should be able to see different charts based on methodology (perhaps as tabs in the UI, or if the datasets are similar enough, a dropdown that uses the other methodologies dataset).


