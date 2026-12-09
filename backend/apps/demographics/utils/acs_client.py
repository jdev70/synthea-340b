import requests
from django.conf import settings

class ACSClient:
    BASE_URL = "https://api.census.gov/data/2022/acs/acs5"
    
    def __init__(self, api_key=None):
        self.api_key = api_key or getattr(settings, 'CENSUS_API_KEY', None)

    def get_county_data(self, state_fips, county_fips, variables):
        """
        Fetch data for a specific county.
        variables: list of variable codes (e.g. ['B01001_001E', 'B19013_001E'])
        """
        get_vars = "NAME," + ",".join(variables)
        params = {
            "get": get_vars,
            "for": f"county:{county_fips}",
            "in": f"state:{state_fips}"
        }
        if self.api_key:
            params["key"] = self.api_key
            
        return self._make_request(params)
        
    def get_block_group_data(self, state_fips, county_fips, variables):
        """
        Fetch data for all block groups in a specific county.
        """
        get_vars = "NAME," + ",".join(variables)
        params = {
            "get": get_vars,
            "for": "block group:*",
            "in": f"state:{state_fips} county:{county_fips} tract:*"
        }
        if self.api_key:
            params["key"] = self.api_key
            
        return self._make_request(params)

    def _make_request(self, params):
        response = requests.get(self.BASE_URL, params=params)
        try:
            response.raise_for_status()
        except requests.exceptions.HTTPError as e:
            print("HTTP Error:", e)
            print("Response Body:", response.text)
            raise
        
        # The Census API returns a list of lists. The first list is the headers.
        try:
            data = response.json()
        except Exception as e:
            print("JSON Decode Error:", e)
            with open("response_error.html", "w", encoding="utf-8") as f:
                f.write(response.text)
            print("Wrote response to response_error.html")
            raise
        if not data:
            return []
            
        headers = data[0]
        results = []
        for row in data[1:]:
            results.append(dict(zip(headers, row)))
            
        return results
